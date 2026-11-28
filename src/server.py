"""Local web console for the TradeZero locate assistant.

Serves a single-page UI (web/index.html) plus a JSON API. Mic capture and
Whisper transcription happen server-side (same tested pipeline as the CLI);
the browser triggers listening and renders state. Localhost only.

Run:  python3 src/server.py [--mock] [--port 8765]
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import access
import dt_api
import report
import rules
import voice
from tz_api import TradeZeroClient, TradeZeroError, STATUS, OFFERED, sellback_ok

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text())
ACCEPT_WINDOW_S = 30

# --- shared state ---------------------------------------------------------

LOCK = threading.Lock()
PENDING: dict | None = None   # the currently offered quote awaiting accept/pass
BUSY = threading.Lock()       # serializes mic + quote flows
DILUTION: dt_api.DilutionService | None = None  # setup check; None = not configured
SETUP_SYMBOL: str | None = None                 # last ticker quoted, shown in the panel


def load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    import os
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


def say(text: str) -> None:
    if CONFIG.get("speak"):
        subprocess.Popen(["say", text], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)


def log_quote(record: dict) -> None:
    path = ROOT / CONFIG["log_file"]
    path.parent.mkdir(exist_ok=True)
    record["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    record["mode"] = MODE
    if DILUTION and not str(record.get("result", "")).startswith("SELLBACK"):
        seen = DILUTION.snapshot(record.get("symbol", ""))  # cache only, never waits
        if seen:
            record["dt"] = seen
    with path.open("a") as f:
        f.write(json.dumps(record) + "\n")


def fmt_rate(rate: float) -> str:
    cents = rate * 100
    return f"{cents:.2f} cents a share" if cents < 1 else f"{cents:.0f} cents a share"


# --- flows ----------------------------------------------------------------

def flow_locate(qty: int, symbol: str) -> dict:
    global PENDING, SETUP_SYMBOL
    symbol = symbol.upper()
    SETUP_SYMBOL = symbol
    if DILUTION:
        DILUTION.prefetch(symbol)  # background: never delays the quote
    import math
    rounded = max(100, math.ceil(qty / 100) * 100)
    quote_req_id = f"Q-{symbol}-{uuid.uuid4().hex[:8].upper()}"
    CLIENT.quote_locate(symbol, rounded, quote_req_id)
    row = CLIENT.poll_quote(quote_req_id, CONFIG["polling"])

    if row is None:
        say(f"No quote came back for {symbol}.")
        log_quote({"symbol": symbol, "qty": rounded, "result": "NO_QUOTE"})
        return {"status": "no_quote", "symbol": symbol}
    st = row.get("locateStatus")
    if st != OFFERED:
        detail = str(row.get("text", "")).strip()
        say(f"{symbol} locate {STATUS.get(st, st)}. {detail}")
        log_quote({"symbol": symbol, "qty": rounded,
                   "result": STATUS.get(st, str(st)), "detail": detail})
        return {"status": "rejected_by_broker", "symbol": symbol,
                "broker_status": STATUS.get(st, str(st)), "detail": detail}

    rate = float(row["locatePrice"])
    total = round(rate * int(row["locateShares"]), 2)
    verdict = rules.evaluate(rate, CONFIG["rules"])
    base = {"symbol": symbol, "qty": rounded, "rate": rate, "total": total,
            "quoteReqID": quote_req_id}

    if verdict["action"] == rules.AUTO_REJECT:
        CLIENT.cancel_locate(quote_req_id)
        limit_c = CONFIG["rules"]["auto_reject_at_per_share"] * 100
        say(f"Rejected. {symbol} quoted at {fmt_rate(rate)} — "
            f"over your {limit_c:.0f} cent limit.")
        log_quote({**base, "result": "AUTO_REJECT"})
        return {"status": "auto_rejected", **base}

    with LOCK:
        PENDING = {**base, "warn": verdict["warn"],
                   "expires_at": time.time() + ACCEPT_WINDOW_S}
    warn = "Warning — " if verdict["warn"] else ""
    say(f"{warn}{symbol}, {rounded} shares at {fmt_rate(rate)} — "
        f"{total:.2f} dollars total. Accept?")
    return {"status": "offered", **base, "warn": verdict["warn"],
            "expires_in": ACCEPT_WINDOW_S}


def flow_answer(accept: bool) -> dict:
    global PENDING
    with LOCK:
        p = PENDING
        if p is None:
            return {"status": "no_pending"}
        if time.time() > p["expires_at"]:
            PENDING = None
            log_quote({**_strip(p), "result": "EXPIRED_UNANSWERED"})
            say(f"Quote expired for {p['symbol']}.")
            return {"status": "expired", "symbol": p["symbol"]}
        PENDING = None
    if accept:
        out = CLIENT.accept_locate(p["quoteReqID"])
        ok = str(out.get("locateAcceptSent", "")).lower() == "true"
        result = "ACCEPTED" if ok else "ACCEPT_FAILED"
        log_quote({**_strip(p), "result": result})
        say(f"Accepted — {p['qty']} {p['symbol']} for {p['total']:.2f} dollars."
            if ok else f"Accept failed for {p['symbol']}.")
        return {"status": result.lower(), **_strip(p)}
    CLIENT.cancel_locate(p["quoteReqID"])
    log_quote({**_strip(p), "result": "PASSED"})
    say(f"Passed on {p['symbol']}.")
    return {"status": "passed", **_strip(p)}


def _strip(p: dict) -> dict:
    return {k: v for k, v in p.items() if k not in ("expires_at", "warn")}


def flow_listen(context: str) -> dict:
    """Record one utterance and act on it. context: 'command' | 'answer'."""
    wav = "/tmp/tz-locate-web.wav"
    mic = CONFIG.get("mic_device") or None
    mic_name = mic or "macOS default input"
    if not voice.record(wav, device=mic):
        return {"status": "mic_error", "mic": mic_name}
    text = voice.transcribe(wav)
    if not text:
        return {"status": "heard_nothing", "mic": mic_name}
    parsed = voice.parse_command(text)
    out = {"heard": text, "parsed": parsed}

    if context == "answer" or PENDING is not None:
        if parsed["cmd"] == "accept":
            return {**out, **flow_answer(True)}
        if parsed["cmd"] == "pass":
            return {**out, **flow_answer(False)}
        if PENDING is not None:
            return {**out, "status": "say_accept_or_pass"}
    if parsed["cmd"] == "locate":
        return {**out, **flow_locate(parsed["qty"], parsed["symbol"])}
    if parsed["cmd"] == "sellback":
        req = f"S-{parsed['symbol']}-{uuid.uuid4().hex[:8].upper()}"
        r = CLIENT.sell_back(parsed["symbol"], parsed["qty"], req)
        ok = sellback_ok(r)
        log_quote({"symbol": parsed["symbol"], "qty": parsed["qty"], "quoteReqID": req,
                   "result": "SELLBACK_SENT" if ok else "SELLBACK_FAILED"})
        say(f"Sell back {'sent' if ok else 'failed'} for {parsed['symbol']}.")
        return {**out, "status": "sellback_sent" if ok else "sellback_failed"}
    if parsed["cmd"] == "sweep":
        return {**out, **flow_sweep()}
    if parsed["cmd"] == "inventory":
        return {**out, "status": "inventory", "inventory": CLIENT.inventory()}
    hint = parsed.get("hint", "")
    say(f"Didn't catch that{': ' + hint if hint else ''}. Try again.")
    return {**out, "status": "not_understood", "hint": hint}


def flow_sweep() -> dict:
    """Sell back every unused locate share. Refund-only; failures reported
    per symbol (e.g. Single Use inventory tied to a short can't be refunded)."""
    try:
        inv = CLIENT.inventory()
    except TradeZeroError as e:
        return {"status": "api_error", "error": str(e)}
    results, swept_shares, failed = [], 0, []
    for row in inv:
        symbol = row.get("symbol")
        avail = int(row.get("available", row.get("locateShares", 0)) or 0)
        if not symbol or avail <= 0:
            continue
        req = f"S-{symbol}-{uuid.uuid4().hex[:8].upper()}"
        try:
            r = CLIENT.sell_back(symbol, avail, req)
            ok = sellback_ok(r)
        except TradeZeroError as e:
            ok, r = False, {"text": str(e)}
        log_quote({"symbol": symbol, "qty": avail, "quoteReqID": req,
                   "result": "SELLBACK_SENT" if ok else "SELLBACK_FAILED"})
        results.append({"symbol": symbol, "qty": avail, "ok": ok,
                        "detail": str(r.get("text", "")).strip()})
        if ok:
            swept_shares += avail
        else:
            failed.append(symbol)
    if not results:
        say("Nothing to sweep — no unused locate shares.")
        return {"status": "nothing_to_sweep", "results": []}
    msg = f"Sell-back sent for {swept_shares} shares across " \
          f"{sum(1 for x in results if x['ok'])} symbols. TradeZero still has to process it."
    if failed:
        msg += f" Failed: {', '.join(failed)}."
    say(msg)
    return {"status": "swept", "swept_shares": swept_shares, "results": results}


def today_history() -> list[dict]:
    path = ROOT / CONFIG["log_file"]
    if not path.exists():
        return []
    today = time.strftime("%Y-%m-%d")
    rows = []
    for line in path.read_text().splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("ts", "").startswith(today):
            rows.append(r)
    return rows[::-1]


# --- account (platform) data ----------------------------------------------
# Locates taken outside this app (ZeroPro etc.) only exist on the account.
# Read-only calls; results cached so the 5 s UI poll doesn't hammer the API.

PLATFORM_TTL_S = 15
CASH_TTL_S = 300
SETTLED = {"ACCEPTED", "SELLBACK_SENT", "SELLBACK_FAILED", "SELLBACK_PENDING",
           "CANCELED", "Rejected", "EXPIRED_UNANSWERED"}  # pending sells kept: they can settle after the day rolls
_platform_cache: dict = {"at": 0.0, "rows": [], "error": None}
_cash_cache: dict = {}
_saved_platform: set | None = None


def platform_log_path() -> Path:
    return (ROOT / CONFIG["log_file"]).parent / "platform_locates.jsonl"


def _save_platform(rows: list[dict]) -> None:
    """Append settled account rows once each, so 7/30-day reports keep them
    after TradeZero's same-day history rolls over. Append-only, like quotes.jsonl."""
    global _saved_platform
    path = platform_log_path()
    if _saved_platform is None:
        _saved_platform = {(r.get("quoteReqID"), r.get("result"))
                           for r in report.load_rows(path)}
    new = [r for r in rows if r.get("result") in SETTLED and r.get("quoteReqID")
           and (r["quoteReqID"], r["result"]) not in _saved_platform]
    if not new:
        return
    path.parent.mkdir(exist_ok=True)
    with path.open("a") as f:
        for r in new:
            f.write(json.dumps(r) + "\n")
            _saved_platform.add((r["quoteReqID"], r["result"]))


def platform_today() -> tuple[list[dict], str | None]:
    """Today's account-wide locate rows (cached), mapped to log-style rows."""
    now = time.time()
    if now - _platform_cache["at"] < PLATFORM_TTL_S:
        return _platform_cache["rows"], _platform_cache["error"]
    try:
        rows = report.platform_rows(CLIENT.locate_history(), MODE)
        err = None
        _save_platform(rows)
    except (TradeZeroError, OSError, ValueError) as e:
        rows, err = _platform_cache["rows"], f"account history unavailable: {e}"
    _platform_cache.update(at=now, rows=rows, error=err)
    return rows, err


def merged_today() -> dict:
    log_rows = today_history()
    plat, err = platform_today()
    today = time.strftime("%Y-%m-%d")
    saved = report.normalize_saved(report.load_rows(platform_log_path()))
    acct = [r for r in saved + plat if r.get("ts", "").startswith(today)]
    rows = report.merge_rows(log_rows, acct)
    rows.sort(key=lambda r: r.get("ts", ""), reverse=True)
    return {"history": rows, "platform_error": err}


def account_cash(days: int | None) -> dict:
    """Posted locate fees/credits/borrow from the cash ledger (cached 5 min)."""
    start, n = report.window(days)
    key = (start, n)
    hit = _cash_cache.get(key)
    if hit and time.time() - hit["at"] < CASH_TTL_S:
        return hit["data"]
    try:
        data = {**report.cash_summary(CLIENT.cash_transactions(start, n)),
                "start": start, "days": n, "mode": MODE}
    except (TradeZeroError, OSError, ValueError) as e:
        data = {"error": f"cash ledger unavailable: {e}", "start": start, "days": n}
    _cash_cache[key] = {"at": time.time(), "data": data}
    return data


# --- HTTP -----------------------------------------------------------------

ALLOWED_NETS = access.parse_networks(CONFIG.get("allowed_networks"))
_refused_logged: set = set()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def _refuse_outsiders(self) -> bool:
        """403 anything not from this Mac, the home network or Tailscale.
        Returns True if the request was refused (caller must stop)."""
        ip = self.client_address[0]
        if not access.client_allowed(ip, ALLOWED_NETS):
            why = "not local network or Tailscale"
        elif access.relayed_from_public(self.headers):
            why = "relayed from the public internet (Tailscale Funnel)"
        else:
            return False
        if (ip, why) not in _refused_logged:  # one line per source, not per request
            _refused_logged.add((ip, why))
            print(f"refused request from {ip}: {why}", file=sys.stderr, flush=True)
        body = b"Forbidden: this console only answers local-network and Tailscale devices.\n"
        self.send_response(403)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return True

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self._refuse_outsiders():
            return
        if self.path in ("/", "/index.html"):
            body = (ROOT / "web" / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/state":
            with LOCK:
                p = PENDING
                pending = None
                if p:
                    remaining = max(0, p["expires_at"] - time.time())
                    pending = {**_strip(p), "warn": p["warn"],
                               "expires_in": round(remaining, 1)}
            self._json({"mode": MODE, "rules": CONFIG["rules"],
                        "pending": pending, "busy": BUSY.locked(),
                        "dilution": DILUTION is not None,
                        "dilution_auto": DILUTION.auto if DILUTION else None,
                        "setup_symbol": SETUP_SYMBOL})
        elif self.path == "/api/history":
            self._json(merged_today())
        elif self.path.startswith("/api/report"):
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            raw_days = (q.get("days") or ["7"])[0]
            mode = (q.get("mode") or ["real"])[0]
            if mode not in ("real", "mock", "all"):
                return self._json({"error": "mode must be real, mock or all"}, 400)
            try:
                days = None if raw_days == "all" else max(1, int(raw_days))
            except ValueError:
                return self._json({"error": "days must be a number or 'all'"}, 400)
            plat, _ = platform_today()
            saved = report.normalize_saved(report.load_rows(platform_log_path()))
            extra = saved + plat  # merge_rows picks the latest state per request
            out = report.report(ROOT / CONFIG["log_file"], days, mode,
                                extra_rows=extra)
            out["account"] = account_cash(days)
            self._json(out)
        elif self.path.startswith("/api/dilution"):
            from urllib.parse import parse_qs, urlparse
            url = urlparse(self.path)
            query = parse_qs(url.query)
            symbol = (query.get("symbol") or [""])[0]
            if DILUTION and url.path == "/api/dilution/usage":
                return self._json(DILUTION.usage())
            if url.path not in ("/api/dilution", "/api/dilution/instruments"):
                return self._json({"error": "not found"}, 404)
            if DILUTION is None:
                return self._json({"error": "setup check is not configured"}, 404)
            if not symbol:
                return self._json({"error": "symbol is required"}, 400)
            if url.path == "/api/dilution":
                # lookup=1 is the panel's button: fetch even with auto off
                asked = True if query.get("lookup") == ["1"] else None
                found = DILUTION.summary(symbol, fetch=asked)
            else:
                found = DILUTION.instruments(symbol)
            self._json({**found, "rules": DILUTION.rules})
        elif self.path == "/api/inventory":
            try:
                self._json({"inventory": CLIENT.inventory()})
            except TradeZeroError as e:
                self._json({"error": str(e)}, 502)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if self._refuse_outsiders():
            return
        n = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(n) or b"{}") if n else {}
        try:
            if self.path == "/api/listen":
                if not BUSY.acquire(blocking=False):
                    return self._json({"status": "busy"}, 409)
                try:
                    self._json(flow_listen(payload.get("context", "command")))
                finally:
                    BUSY.release()
            elif self.path == "/api/command":
                parsed = voice.parse_command(payload.get("text", ""))
                if parsed["cmd"] == "locate":
                    self._json(flow_locate(parsed["qty"], parsed["symbol"]))
                elif parsed["cmd"] == "accept":
                    self._json(flow_answer(True))
                elif parsed["cmd"] == "pass":
                    self._json(flow_answer(False))
                elif parsed["cmd"] == "sweep":
                    self._json(flow_sweep())
                elif parsed["cmd"] == "sellback":
                    req = f"S-{parsed['symbol']}-{uuid.uuid4().hex[:8].upper()}"
                    r = CLIENT.sell_back(parsed["symbol"], parsed["qty"], req)
                    ok = sellback_ok(r)
                    log_quote({"symbol": parsed["symbol"], "qty": parsed["qty"],
                               "quoteReqID": req,
                               "result": "SELLBACK_SENT" if ok else "SELLBACK_FAILED"})
                    self._json({"status": "sellback_sent" if ok else "sellback_failed"})
                else:
                    self._json({"status": "not_understood", "parsed": parsed,
                                "hint": parsed.get("hint", "")})
            elif self.path == "/api/accept":
                self._json(flow_answer(True))
            elif self.path == "/api/pass":
                self._json(flow_answer(False))
            elif self.path == "/api/sweep":
                self._json(flow_sweep())
            elif self.path == "/api/dilution/auto":
                if DILUTION is None:
                    return self._json({"error": "setup check is not configured"}, 404)
                on = payload.get("on")
                if not isinstance(on, bool):
                    return self._json({"error": "on must be true or false"}, 400)
                saved = DILUTION.set_auto(on)
                self._json({"auto": DILUTION.auto, "saved": saved})
            else:
                self._json({"error": "not found"}, 404)
        except TradeZeroError as e:
            self._json({"status": "api_error", "error": str(e)}, 502)


def lan_ip() -> str:
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 80))  # no packets sent; just picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "0.0.0.0"
    finally:
        s.close()


def dilution_service(mode: str) -> dt_api.DilutionService | None:
    """Mock mode uses invented data and never calls out. Live mode needs
    DT_API_KEY in .env; without it the console runs as before."""
    import os
    rules = CONFIG.get("dilution") or {}
    if mode == "mock":
        return dt_api.DilutionService(dt_api.MockDilutionClient(), rules)
    key = os.environ.get("DT_API_KEY", "").strip()
    if not key:
        return None
    logs = (ROOT / CONFIG["log_file"]).parent
    return dt_api.DilutionService(dt_api.DilutionClient(key), rules,
                                  logs / "dilution_cache.json",
                                  settings_path=logs / "dilution_settings.json")


def main() -> None:
    global CLIENT, MODE, DILUTION
    load_env()
    MODE = "mock" if "--mock" in sys.argv else CONFIG["mode"]
    port = 8765
    if "--port" in sys.argv:
        port = int(sys.argv[sys.argv.index("--port") + 1])
    if MODE == "mock":
        from mock_api import MockTradeZeroClient
        CLIENT = MockTradeZeroClient()
    else:
        CLIENT = TradeZeroClient(CONFIG["base_url"], CONFIG["account_id"])
    DILUTION = dilution_service(MODE)

    host = "127.0.0.1"
    if "--lan" in sys.argv:
        host = "0.0.0.0"
        print(f"Locate console ({MODE} mode) on ALL interfaces:")
        print(f"  this Mac:      http://127.0.0.1:{port}")
        print(f"  from your LAN: http://{lan_ip()}:{port}")
        print("  Answers only this Mac, private home-network addresses and Tailscale")
        print("  devices (allowed_networks); Tailscale Funnel requests are refused.")
    else:
        print(f"Locate console ({MODE} mode): http://127.0.0.1:{port}")
        print("  (this Mac only — start with --lan to allow other devices)")
    sys.stdout.flush()
    serve(host, port)


def serve(host: str, port: int, retry_s: int = 30) -> None:
    """Bind and serve. If the port is taken (usually a second copy of the
    console, e.g. one started in Terminal while the launchd job runs), wait
    and retry instead of exiting: an exit makes launchd restart the job every
    ~10 s and fills logs/console.err (230 'Address already in use' tracebacks
    were found on 2026-10-30)."""
    import errno
    import urllib.request
    warned = False
    while True:
        try:
            httpd = ThreadingHTTPServer((host, port), Handler)
        except OSError as e:
            if e.errno != errno.EADDRINUSE:
                raise
            if not warned:
                who = "something else"
                try:
                    with urllib.request.urlopen(
                            f"http://127.0.0.1:{port}/api/state", timeout=2) as r:
                        if b'"mode"' in r.read():
                            who = "another locate console"
                except Exception:
                    pass
                print(f"port {port} is in use by {who}; waiting — retrying every "
                      f"{retry_s} s (stop the other copy to hand over)",
                      file=sys.stderr, flush=True)
                warned = True
            time.sleep(retry_s)
            continue
        if warned:
            print(f"port {port} is free — console started", file=sys.stderr, flush=True)
        httpd.serve_forever()
        return


if __name__ == "__main__":
    main()
