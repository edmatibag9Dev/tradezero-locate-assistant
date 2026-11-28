"""Tests for the setup check data (src/dt_api.py). No network.
Run: python3 tests/test_dilution.py"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import dt_api  # noqa: E402

passed = failed = 0
RULES = {"cash_runway_max_months": 9, "float_preferred_max_m": 5}  # test values only


def check(name, got, want):
    global passed, failed
    ok = got == want
    passed += ok
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}: got {got!r}" + ("" if ok else f", want {want!r}"))


class Counting(dt_api.MockDilutionClient):
    def __init__(self, fail: int | None = None):
        self.calls: list[str] = []
        self.fail = fail

    def _row(self, symbol):
        self.calls.append(symbol)
        if self.fail:
            raise dt_api.DilutionError(self.fail, "x")
        return super()._row(symbol)


def verdict(cash=None, runway=None, size=None, rules=RULES):
    return dt_api.judge({"cash": {"cash_m": cash, "runway_mo": runway},
                         "float": {"float_m": size}}, rules)


# verdicts
check("short runway passes", verdict(2, 8.9)["cash"], "pass")
check("runway at limit fails", verdict(2, 9)["cash"], "fail")
check("negative cash passes", verdict(-1, None)["cash"], "pass_negative")
check("negative cash beats long runway", verdict(-1, 100)["cash"], "pass_negative")
check("no runway is unknown", verdict(2, None)["cash"], "unknown")
check("no data is unknown", dt_api.judge({}, RULES),
      {"cash": "unknown", "float": "unknown"})
check("small float preferred", verdict(size=4.9)["float"], "preferred")
check("float at limit not preferred", verdict(size=5)["float"], "not_preferred")
check("no thresholds, no verdict", verdict(1, 1, 1, rules={}),
      {"cash": None, "float": None})

# shaping
check("no estimate hides cash",
      dt_api.shape_cash({"hasEstCurrentCash": False, "estCurrentCash": 3})["cash_m"], None)
check("invalid rating hidden",
      dt_api.shape_rating({"hasValidRating": False, "offeringAbilityRating": "High",
                           "cashNeedRating": "Low"}), {"offering": None, "need": None})
check("unknown rating level hidden",
      dt_api.shape_rating({"hasValidRating": True, "offeringAbilityRating": "<b>",
                           "cashNeedRating": "Low"}), {"offering": None, "need": "Low"})
check("overall risk is not carried",
      "overall" in dt_api.shape_rating({"hasValidRating": True, "overallRating": "High"}),
      False)
inst = dt_api.shape_instruments(dt_api.MockDilutionClient().instruments("WARN")[0])
check("gray instruments counted, not listed", (len(inst["items"]), inst["inactive"]), (3, 1))
check("red listed first", [i["color"] for i in inst["items"]], ["red", "red", "yellow"])

# service and cache
c = Counting()
s = dt_api.DilutionService(c, RULES)
check("snapshot before lookup", s.snapshot("WARN"), None)
check("snapshot makes no calls", c.calls, [])
r = s.summary("warn")
check("symbol upper-cased", r["symbol"], "WARN")
check("three lookups", len(c.calls), 3)
s.summary("WARN")
check("second lookup is cached", len(c.calls), 3)
check("snapshot after lookup", s.snapshot("WARN"),
      {"cash_m": 1.8, "runway_mo": 2.4, "float_m": 1.9, "offering": "High", "need": "High"})
check("instruments not fetched by summary", s.snapshot("WARN").get("items"), None)
s.instruments("WARN")
s.instruments("WARN")
check("instruments fetched once", len(c.calls), 4)

r = s.summary("ZZZZ")
check("uncovered ticker", r["cash"]["status"], "not_covered")
check("uncovered never passes", r["verdict"], {"cash": "unknown", "float": "unknown"})
n = len(c.calls)
s.summary("ZZZZ")
check("not covered is cached", len(c.calls), n)
check("bad ticker makes no call",
      (s.summary("A/../B")["float"]["status"], s.instruments("BRK.A")["status"], len(c.calls)),
      ("not_covered", "not_covered", n))

for code, want in ((429, "limit"), (401, "bad_key"), (403, "not_in_plan"), (500, "error")):
    c = Counting(fail=code)
    s = dt_api.DilutionService(c, RULES)
    check(f"{code} reported", s.summary("WARN")["cash"]["status"], want)
    s.summary("WARN")
    check(f"{code} retried, not cached", len(c.calls), 6)

with tempfile.TemporaryDirectory() as d:
    path = Path(d) / "cache.json"
    day = ["2026-01-01"]
    c = Counting()
    dt_api.DilutionService(c, RULES, path, today=lambda: day[0]).summary("WARN")
    again = dt_api.DilutionService(c, RULES, path, today=lambda: day[0])
    again.summary("WARN")
    check("cache survives a restart", len(c.calls), 3)
    check("cache holds no key", "x-api-key" in path.read_text(), False)
    day[0] = "2026-01-02"
    check("yesterday is not a snapshot", again.snapshot("WARN"), None)
    again.summary("WARN")
    check("new day refetches", len(c.calls), 6)
    path.write_text("not json")
    check("corrupt cache ignored",
          dt_api.DilutionService(c, RULES, path).summary("WARN")["float"]["float_m"], 1.9)
    check("cache rewritten", "WARN" in json.loads(path.read_text()), True)

# usage count
c = Counting()
s = dt_api.DilutionService(c, RULES)


def used(label):
    return next(r["used"] for r in s.usage()["rows"] if r["label"] == label)


check("nothing used yet", used("Dilution rating"), 0)
s.summary("WARN")
check("count refreshes after a lookup", used("Dilution rating"), 1)
check("instruments not counted by summary", used("Instruments"), 0)
s.instruments("WARN")
check("instruments counted on request", used("Instruments"), 1)
s.summary("WARN")
check("cached ticker not recounted", used("Float"), 1)
s.summary("ZZZZ")
check("uncovered ticker not counted", used("Float"), 1)
shaped = dt_api.shape_usage({"tier": "pro", "endpoints": [
    {"path": "/v2/float/:ticker"},
    {"path": "/v2/dilution/instruments/:ticker",
     "quota": {"used": 50, "limit": 50, "extraTickers": {"remaining": 3}}}]})
rows = {r["label"]: r for r in shaped["rows"]}
check("no quota means no cap", (rows["Float"]["included"], rows["Float"]["limit"]), (True, None))
check("route outside the plan", rows["Cash position"]["included"], False)
check("extra tickers reported", rows["Instruments"]["extra"], 3)


class Broken(Counting):
    def usage(self):
        raise dt_api.DilutionError(429, "x")


check("usage limit reported", dt_api.DilutionService(Broken(), RULES).usage(), {"status": "limit"})

# auto lookup switch
c = Counting()
s = dt_api.DilutionService(c, RULES)
check("auto is on by default", s.auto, True)
s.set_auto(False)
s.prefetch("WARN")
r = s.summary("WARN")
check("off: no API call", c.calls, [])
check("off: parts say off", [r[k]["status"] for k in ("cash", "float", "rating")], ["off"] * 3)
check("off: never passes", r["verdict"], {"cash": "unknown", "float": "unknown"})
check("off: nothing to log", s.snapshot("WARN"), None)
check("asked: looks up", (s.summary("WARN", fetch=True)["cash"]["status"], len(c.calls)), ("ok", 3))
check("off: cached answer still shown",
      (s.summary("WARN")["float"]["float_m"], len(c.calls)), (1.9, 3))
s.instruments("WARN")
check("off: instruments still work on request", len(c.calls), 4)
s.set_auto(True)
s.summary("MIDD")
check("back on: looks up", len(c.calls), 7)

with tempfile.TemporaryDirectory() as d:
    path = Path(d) / "settings.json"
    s = dt_api.DilutionService(Counting(), RULES, settings_path=path)
    check("setting saved", s.set_auto(False), True)
    check("off survives a restart",
          dt_api.DilutionService(Counting(), RULES, settings_path=path).auto, False)
    path.write_text("[]")
    check("bad settings file means on",
          dt_api.DilutionService(Counting(), RULES, settings_path=path).auto, True)
    unwritable = dt_api.DilutionService(Counting(), RULES, settings_path=Path(d))
    check("unsaved change still applies", (unwritable.set_auto(False), unwritable.auto),
          (False, False))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
