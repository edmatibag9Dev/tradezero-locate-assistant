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

    def _row(self, symbol: str):
        if symbol not in self.DATA:
            raise DilutionError(404, "Ticker not in coverage")
        return self.DATA[symbol]

    def cash_position(self, symbol: str) -> dict:
        cash, runway, burn = self._row(symbol)[:3]
        return {"ticker": symbol, "hasEstCurrentCash": True, "estCurrentCash": cash,
                "monthsCashRunway": runway, "quarterlyOperatingCashflow": burn,
                "lastReportedCashDate": "2026-09-30"}

    def float_shares(self, symbol: str) -> dict:
        return {"ticker": symbol, "float": self._row(symbol)[3]}

    def rating(self, symbol: str) -> dict:
        row = self._row(symbol)
        return {"ticker": symbol, "hasValidRating": True,
                "offeringAbilityRating": row[4], "cashNeedRating": row[5]}

    def instruments(self, symbol: str) -> tuple[dict, dict | None]:
        self._row(symbol)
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
                 cache_path: Path | None = None, today=None):
        self.client = client
        self.rules = rules or {}
        self._path = cache_path
        self._today = today or (lambda: time.strftime("%Y-%m-%d"))
        self._lock = threading.Lock()
        self._symbol_locks: dict[str, threading.Lock] = {}
        self._cache = self._read()

    def _read(self) -> dict:
        if self._path is None or not self._path.exists():
            return {}
        try:
            data = json.loads(self._path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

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

    def summary(self, symbol: str) -> dict:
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
                t = threading.Thread(
                    target=lambda n=name, m=method, s=shape:
                        got.__setitem__(n, self._fetch(symbol, m, s)), daemon=True)
                t.start()
                threads.append(t)
            for t in threads:
                t.join()
            fresh = {n: v for n, v in got.items()
                     if n not in cache and v["status"] in self.KEEP}
            if fresh:
                cache.update(fresh)
                self._save()
        return {"symbol": symbol, **got, "verdict": judge(got, self.rules)}

    def prefetch(self, symbol: str) -> None:
        """Start a lookup without waiting, so a quote is never delayed."""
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
                if result["status"] not in self.KEEP:
                    return {"symbol": symbol, **result}
                cache["instruments"] = result
                self._save()
            return {"symbol": symbol, **cache["instruments"]}
