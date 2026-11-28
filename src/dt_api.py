"""Dilution Tracker data for the console's setup check. Read-only, stdlib only.

Display only: nothing here feeds the locate rules, and nothing here may accept,
cancel or sell a locate. API: https://docs.dilutiontracker.com/v2/

The plan's monthly limits count distinct tickers, so answers are cached per
ticker per day, and dilutive instruments are fetched only when asked for.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = "https://api.dilutiontracker.com"
TICKER = re.compile(r"^[A-Z]{1,5}$")
LEVELS = ("Low", "Medium", "High")

# Amount field and unit shown for each instrument type: (label, field, unit).
INSTRUMENTS = {
    "atm": ("ATM program", "remainingAtmCapacity", "usd"),
    "shelf": ("Shelf", "currentRaisableAmount", "usd"),
    "equityLine": ("Equity line", "remainingEquityLineCapacity", "usd"),
    "s1Offering": ("S-1 offering", "anticipatedDealSize", "usd"),
    "warrant": ("Warrants", "remainingWarrantsOutstanding", "shares"),
    "convertibleNote": ("Convertible note", "remainingPrincipalAmount", "usd"),
    "convertiblePreferred": ("Convertible preferred", "remainingDollarAmount", "usd"),
}


# Routes this console uses, in the order the usage card lists them.
USAGE_ROUTES = (("/v2/dilution/ratings/:ticker", "Dilution rating"),
                ("/v2/dilution/instruments/:ticker", "Instruments"),
                ("/v2/cash-position/:ticker", "Cash position"),
                ("/v2/float/:ticker", "Float"))
USAGE_TTL_S = 60


class DilutionError(RuntimeError):
    def __init__(self, status: int | None, message: str):
        super().__init__(message)
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: it would carry the API key to another address."""

    def redirect_request(self, *a, **k):
        return None


class DilutionClient:
    def __init__(self, api_key: str, timeout: float = 6):
        self._key = api_key
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def _get(self, path: str) -> tuple[dict, dict]:
        req = urllib.request.Request(BASE_URL + path, headers={
            "x-api-key": self._key, "Accept": "application/json",
            "User-Agent": "locate-console"})
        try:
            with self._opener.open(req, timeout=self._timeout) as r:
                return json.loads(r.read()), dict(r.headers)
        except urllib.error.HTTPError as e:
            raise DilutionError(e.code, f"Dilution Tracker answered {e.code}") from None
        except (OSError, ValueError) as e:  # network, timeout, bad JSON
            raise DilutionError(None, f"Dilution Tracker unreachable: {e}") from None

    def cash_position(self, symbol: str) -> dict:
        return self._get(f"/v2/cash-position/{symbol}")[0]

    def float_shares(self, symbol: str) -> dict:
        return self._get(f"/v2/float/{symbol}")[0]

    def rating(self, symbol: str) -> dict:
        return self._get(f"/v2/dilution/ratings/{symbol}")[0]

    def usage(self) -> dict:
        return self._get("/v2/me/usage")[0]  # costs no ticker quota

    def instruments(self, symbol: str) -> tuple[dict, dict | None]:
        body, headers = self._get(f"/v2/dilution/instruments/{symbol}")
        h = {k.lower(): v for k, v in headers.items()}
        quota = None
        if "x-quota-used" in h and "x-quota-limit" in h:
            quota = {"used": h["x-quota-used"], "limit": h["x-quota-limit"]}
        return body, quota


class MockDilutionClient:
    """Invented data for mock mode — one symbol per panel state. No network."""

    # symbol: (est. cash $M, runway months, quarterly op. cash $M, float M, offering, need)
    DATA = {
        "WARN": (1.8, 2.4, -2.3, 1.9, "High", "High"),
        "CHEP": (-0.9, -1.3, -2.1, 0.8, "High", "High"),
        "MIDD": (5.6, 4.1, -4.1, 11.4, "Medium", "High"),
        "EXPN": (42.5, 31.0, -4.1, 14.8, "Low", "Low"),
    }

    LIMITS = {"/v2/dilution/ratings/:ticker": 20, "/v2/dilution/instruments/:ticker": 10,
              "/v2/cash-position/:ticker": 100, "/v2/float/:ticker": 100}

    def usage(self) -> dict:
        used = getattr(self, "_used", {})
        return {"tier": "mock", "resetsAt": "2026-12-01T00:00:00.000Z", "endpoints": [
            {"path": path, "quota": {"used": len(used.get(path, ())), "limit": limit}}
            for path, limit in self.LIMITS.items()]}

    def _counted(self, path: str, symbol: str):
        row = self._row(symbol)  # raises first: an uncovered ticker is never counted
        self.__dict__.setdefault("_used", {}).setdefault(path, set()).add(symbol)
        return row

    def _row(self, symbol: str):
        if symbol not in self.DATA:
            raise DilutionError(404, "Ticker not in coverage")
        return self.DATA[symbol]

    def cash_position(self, symbol: str) -> dict:
        cash, runway, burn = self._counted("/v2/cash-position/:ticker", symbol)[:3]
        return {"ticker": symbol, "hasEstCurrentCash": True, "estCurrentCash": cash,
                "monthsCashRunway": runway, "quarterlyOperatingCashflow": burn,
                "lastReportedCashDate": "2026-09-30"}

    def float_shares(self, symbol: str) -> dict:
        row = self._counted("/v2/float/:ticker", symbol)
        return {"ticker": symbol, "float": row[3]}

    def rating(self, symbol: str) -> dict:
        row = self._counted("/v2/dilution/ratings/:ticker", symbol)
        return {"ticker": symbol, "hasValidRating": True,
                "offeringAbilityRating": row[4], "cashNeedRating": row[5]}

    def instruments(self, symbol: str) -> tuple[dict, dict | None]:
        self._counted("/v2/dilution/instruments/:ticker", symbol)
        return {"ticker": symbol, "instruments": [
            {"securityType": "atm", "securityName": "Mock ATM", "cardColor": "red",
             "remainingAtmCapacity": 4_200_000},
            {"securityType": "warrant", "securityName": "Mock warrants", "cardColor": "red",
             "remainingWarrantsOutstanding": 1_100_000, "exercisePrice": 3.10},
            {"securityType": "s1Offering", "securityName": "Mock S-1", "cardColor": "yellow",
             "anticipatedDealSize": 8_000_000},
            {"securityType": "shelf", "securityName": "Mock old shelf", "cardColor": "gray",
             "currentRaisableAmount": 0},
        ]}, None


# --- shaping --------------------------------------------------------------

def _number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def shape_cash(raw: dict) -> dict:
    has = bool(raw.get("hasEstCurrentCash"))
    return {"cash_m": _number(raw.get("estCurrentCash")) if has else None,
            "runway_mo": _number(raw.get("monthsCashRunway")) if has else None,
            "burn_m": _number(raw.get("quarterlyOperatingCashflow")),
            "reported": raw.get("lastReportedCashDate")}


def shape_float(raw: dict) -> dict:
    return {"float_m": _number(raw.get("float"))}


def shape_rating(raw: dict) -> dict:
    ok = raw.get("hasValidRating", False)

    def level(key):
        v = raw.get(key)
        return v if ok and v in LEVELS else None

    return {"offering": level("offeringAbilityRating"), "need": level("cashNeedRating")}


def shape_instruments(raw: dict) -> dict:
    """Live instruments only (red: can dilute now, yellow: cannot yet)."""
    items, inactive = [], 0
    for row in raw.get("instruments") or []:
        color = row.get("cardColor")
        if color not in ("red", "yellow"):
            inactive += 1
            continue
        kind = row.get("securityType")
        label, field, unit = INSTRUMENTS.get(kind, (str(kind), "", "usd"))
        items.append({"kind": label, "name": row.get("securityName"), "color": color,
                      "amount": _number(row.get(field)), "unit": unit,
                      "price": _number(row.get("exercisePrice",
                                               row.get("conversionPrice")))})
    items.sort(key=lambda i: i["color"] != "red")
    return {"items": items, "inactive": inactive}


def shape_usage(raw: dict) -> dict:
    """Distinct tickers used this month. limit None = no monthly cap;
    a route the plan lacks is listed with "included": False."""
    routes = {e.get("path"): e for e in raw.get("endpoints") or []}
    rows = []
    for path, label in USAGE_ROUTES:
        route = routes.get(path)
        quota = (route or {}).get("quota") or {}
        extra = quota.get("extraTickers") or {}
        rows.append({"label": label, "included": route is not None,
                     "used": _number(quota.get("used")),
                     "limit": _number(quota.get("limit")),
                     "extra": _number(extra.get("remaining"))})
    return {"tier": raw.get("tier"), "resets": raw.get("resetsAt"), "rows": rows}


def judge(parts: dict, rules: dict) -> dict:
    """Compare values with the owner's thresholds (config.json "dilution").
    None = no threshold set. "unknown" = no value: never treated as a pass."""
    out = {"cash": None, "float": None}
    limit = rules.get("cash_runway_max_months")
    if limit is not None:
        cash = parts.get("cash", {})
        amount, runway = cash.get("cash_m"), cash.get("runway_mo")
        if amount is not None and amount < 0:
            out["cash"] = "pass_negative"
        elif runway is None:
            out["cash"] = "unknown"
        else:
            out["cash"] = "pass" if runway < limit else "fail"
    limit = rules.get("float_preferred_max_m")
    if limit is not None:
        size = parts.get("float", {}).get("float_m")
        out["float"] = ("unknown" if size is None
                        else "preferred" if size < limit else "not_preferred")
    return out


def _problem(e: DilutionError) -> str:
    if e.status in (400, 404):
        return "not_covered"
    return {401: "bad_key", 403: "not_in_plan", 429: "limit"}.get(e.status, "error")


class DilutionService:
    """Cached, thread-safe lookups. `cache_path` None keeps the cache in memory."""

    PARTS = (("cash", "cash_position", shape_cash),
             ("float", "float_shares", shape_float),
             ("rating", "rating", shape_rating))
    KEEP = ("ok", "not_covered")  # anything else is retried on the next request

    def __init__(self, client, rules: dict | None = None,
                 cache_path: Path | None = None, today=None,
                 settings_path: Path | None = None):
        self.client = client
        self.rules = rules or {}
        self._path = cache_path
        self._today = today or (lambda: time.strftime("%Y-%m-%d"))
        self._lock = threading.Lock()
        self._symbol_locks: dict[str, threading.Lock] = {}
        self._cache = self._read()
        self._settings_path = settings_path
        self.auto = self._read_auto()  # False: look up only when asked
        self._usage: tuple[float, dict] | None = None
        self._usage_stale = 0  # bumped by each lookup that may have used a ticker
        self._usage_seen = -1

    def _read(self) -> dict:
        if self._path is None or not self._path.exists():
            return {}
        try:
            data = json.loads(self._path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _read_auto(self) -> bool:
        if self._settings_path is None or not self._settings_path.exists():
            return True
        try:
            return json.loads(self._settings_path.read_text()).get("auto") is not False
        except (OSError, ValueError, AttributeError):
            return True

    def set_auto(self, on: bool) -> bool:
        """Turn automatic lookups on or off. Returns False if it could not be
        saved (the choice then lasts only until the console restarts)."""
        self.auto = bool(on)
        if self._settings_path is None:
            return True
        try:
            self._settings_path.parent.mkdir(exist_ok=True)
            self._settings_path.write_text(json.dumps({"auto": self.auto}))
            return True
        except OSError:
            return False

    def _day_cache(self, symbol: str) -> dict:
        """This symbol's entry for today (yesterday's answers are dropped)."""
        with self._lock:
            entry = self._cache.get(symbol)
            if not entry or entry.get("day") != self._today():
                entry = self._cache[symbol] = {"day": self._today(), "parts": {}}
            return entry["parts"]

    def _save(self) -> None:
        if self._path is None:
            return
        with self._lock:
            try:
                self._path.parent.mkdir(exist_ok=True)
                tmp = self._path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self._cache))
                tmp.replace(self._path)
            except (OSError, RuntimeError):  # a cache we cannot write is not fatal
                pass

    def _symbol_lock(self, symbol: str) -> threading.Lock:
        with self._lock:
            return self._symbol_locks.setdefault(symbol, threading.Lock())

    def _fetch(self, symbol: str, method: str, shape) -> dict:
        try:
            raw = getattr(self.client, method)(symbol)
            return {"status": "ok", **shape(raw)}
        except DilutionError as e:
            return {"status": _problem(e)}
        except Exception:  # unexpected response shape must not break the console
            return {"status": "error"}

    def summary(self, symbol: str, fetch: bool | None = None) -> dict:
        """`fetch` None follows the auto setting. Without it only today's cached
        answers are returned; the rest read "off" and no API call is made."""
        fetch = self.auto if fetch is None else fetch
        symbol = symbol.upper()
        if not TICKER.match(symbol):
            parts = {name: {"status": "not_covered"} for name, _, _ in self.PARTS}
            return {"symbol": symbol, **parts, "verdict": judge(parts, self.rules)}
        with self._symbol_lock(symbol):  # a second caller waits, then reads the cache
            cache = self._day_cache(symbol)
            got: dict[str, dict] = {}
            threads = []
            for name, method, shape in self.PARTS:
                if name in cache:
                    got[name] = cache[name]
                    continue
                if not fetch:
                    got[name] = {"status": "off"}
                    continue
                t = threading.Thread(
                    target=lambda n=name, m=method, s=shape:
                        got.__setitem__(n, self._fetch(symbol, m, s)), daemon=True)
                t.start()
                threads.append(t)
            for t in threads:
                t.join()
            if threads:
                self._usage_stale += 1
            fresh = {n: v for n, v in got.items()
                     if n not in cache and v["status"] in self.KEEP}
            if fresh:
                cache.update(fresh)
                self._save()
        return {"symbol": symbol, **got, "verdict": judge(got, self.rules)}

    def prefetch(self, symbol: str) -> None:
        """Start a lookup without waiting, so a quote is never delayed.
        Does nothing while automatic lookups are off."""
        if not self.auto:
            return
        threading.Thread(target=self.summary, args=(symbol,), daemon=True).start()

    def snapshot(self, symbol: str) -> dict | None:
        """What is already cached for the quote log. Never waits or calls the API."""
        with self._lock:
            entry = self._cache.get(symbol.upper())
            if not entry or entry.get("day") != self._today():
                return None
            parts = dict(entry["parts"])
        keys = {"cash": ("cash_m", "runway_mo"), "float": ("float_m",),
                "rating": ("offering", "need")}
        out = {k: parts[name][k] for name, fields in keys.items() if name in parts
               for k in fields if parts[name].get(k) is not None}
        return out or None

    def instruments(self, symbol: str) -> dict:
        symbol = symbol.upper()
        if not TICKER.match(symbol):
            return {"symbol": symbol, "status": "not_covered"}
        with self._symbol_lock(symbol):
            cache = self._day_cache(symbol)
            if "instruments" not in cache:
                try:
                    raw, quota = self.client.instruments(symbol)
                    result = {"status": "ok", **shape_instruments(raw), "quota": quota}
                except DilutionError as e:
                    result = {"status": _problem(e)}
                except Exception:
                    result = {"status": "error"}
                self._usage_stale += 1
                if result["status"] not in self.KEEP:
                    return {"symbol": symbol, **result}
                cache["instruments"] = result
                self._save()
            return {"symbol": symbol, **cache["instruments"]}

    def usage(self) -> dict:
        """Dilution Tracker's own count, so use from other tools (its MCP server,
        scripts) is included. Re-read after a lookup, otherwise once a minute."""
        stale = self._usage_stale
        cached = self._usage
        if cached and stale == self._usage_seen and time.time() - cached[0] < USAGE_TTL_S:
            return cached[1]
        try:
            result = {"status": "ok", **shape_usage(self.client.usage())}
        except DilutionError as e:
            result = {"status": _problem(e)}
        except Exception:
            result = {"status": "error"}
        self._usage, self._usage_seen = (time.time(), result), stale
        return result
