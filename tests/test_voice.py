"""Voice-layer tests.

Part 1: parser unit tests (pure text, fast).
Part 2: end-to-end synthetic audio — macOS `say` speaks each command into a
wav, whisper.cpp transcribes it, the parser maps it. Tests the whole chain
except the physical microphone. Run: python3 tests/test_voice.py
"""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import voice

WATCHLIST = ["IQST", "FRSX", "HSCS", "TWAV", "FOXS", "ROLR", "BOLD", "ATLN"]

failures = 0


def check(name: str, got: dict, want: dict) -> None:
    global failures
    ok = all(got.get(k) == v for k, v in want.items())
    print(f"{'PASS' if ok else 'FAIL'}  {name:<46} -> {got}")
    if not ok:
        failures += 1


# ---- Part 1: parser unit tests -------------------------------------------

print("— parser unit tests —")
cases = [
    ("locate 500 FRSX", {"cmd": "locate", "qty": 500, "symbol": "FRSX"}),
    ("Locate 500 shares of FRSX.", {"cmd": "locate", "qty": 500, "symbol": "FRSX"}),
    ("locate five hundred shares of FRSX", {"cmd": "locate", "qty": 500, "symbol": "FRSX"}),
    ("Quote 1,000 IQST", {"cmd": "locate", "qty": 1000, "symbol": "IQST"}),
    ("locate two hundred fifty shares of BOLD", {"cmd": "locate", "qty": 250, "symbol": "BOLD"}),
    ("locate a thousand HSCS", {"cmd": "locate", "qty": 1000, "symbol": "HSCS"}),
    ("Locate 300 shares of F R S X", {"cmd": "locate", "qty": 300, "symbol": "FRSX"}),
    ("locate 200 FRSK", {"cmd": "locate", "qty": 200, "symbol": "FRSX"}),  # fuzzy
    ("Accept.", {"cmd": "accept"}),
    ("yes", {"cmd": "accept"}),
    ("Pass", {"cmd": "pass"}),
    ("no thanks", {"cmd": "pass"}),
    ("Inventory", {"cmd": "inventory"}),
    ("what are my holdings", {"cmd": "inventory"}),
    ("sell back 100 FRSX", {"cmd": "sellback", "qty": 100, "symbol": "FRSX"}),
    ("sell back everything", {"cmd": "sweep"}),
    ("sell back all unused locates", {"cmd": "sweep"}),
    ("sweep", {"cmd": "sweep"}),
    ("quit", {"cmd": "quit"}),
    ("locate FRSX", {"cmd": "unknown"}),          # no quantity
    ("locate 500", {"cmd": "unknown"}),           # no ticker
    # lone letters are mishearings unless on the watchlist (Oct 13 / Oct 22 "I" quotes)
    ("Locate 100 shares of I.", {"cmd": "unknown"}),
    ("locate 100 A", {"cmd": "unknown"}),
    ("locate 100 shares of X", {"cmd": "unknown"}),
    ("I want to locate 200 shares of FRSX", {"cmd": "locate", "qty": 200, "symbol": "FRSX"}),
    ("locate 300 MVIS", {"cmd": "locate", "qty": 300, "symbol": "MVIS"}),  # off-watchlist, 4 letters
    ("sell back 100 I", {"cmd": "unknown"}),
    ("what a nice day", {"cmd": "unknown"}),
    ("locate F R S X 300", {"cmd": "locate", "qty": 300, "symbol": "FRSX"}),
    ("FRSX locate 300", {"cmd": "locate", "qty": 300, "symbol": "FRSX"}),
    ("I, I want to locate 200 FRSX please", {"cmd": "locate", "qty": 200, "symbol": "FRSX"}),
]

# Spelled tickers are read in full (A and I used to cut them: MIDD -> DD).
for sym in ("MIDD", "ABCD", "IBRX", "IONQ", "UPST", "MMAT", "SIRI", "MARA",
            "AMC", "AAPL", "BIAF", "NVDA", "PLUG", "UAVS", "MU", "UM", "AI",
            "IA", "FA", "CAN", "TO", "ME", "OF", "ON", "IT"):
    spaced = " ".join(sym)
    for text in (f"locate 200 {spaced}", f"locate 200 shares of {', '.join(sym)}.",
                 f"locate {spaced} 200"):
        cases.append((text, {"cmd": "locate", "qty": 200, "symbol": sym}))
cases += [
    ("locate 200 M. I. D. D.", {"cmd": "locate", "qty": 200, "symbol": "MIDD"}),
    ("sell back 100 M A R A", {"cmd": "sellback", "qty": 100, "symbol": "MARA"}),
    # "a" is a letter, not part of the quantity
    ("locate five hundred A M C", {"cmd": "locate", "qty": 500, "symbol": "AMC"}),
    ("locate a hundred A A P L", {"cmd": "locate", "qty": 100, "symbol": "AAPL"}),
    # a spelled ticker is never fuzzy-matched onto a watchlist neighbour
    ("locate 200 B O L", {"cmd": "locate", "qty": 200, "symbol": "BOL"}),
    ("locate 200 B O L D X", {"cmd": "locate", "qty": 200, "symbol": "BOLDX"}),
]
# Pieces, extras or too many letters: ask again, never keep just part.
for heard in ("A B C D E F", "M IDD", "MID D", "MI DD", "A MC", "I ONQ",
              "AT LN", "F R S IT", "M you D D", "M 1 D D", "M1DD",
              "M I of D D", "FRSX now", "F R S ON", "M for DD", "F R of SX",
              "M of IDD"):
    cases.append((f"locate 200 {heard}",
                  {"cmd": "unknown",
                   "hint": "ticker unclear — spell it, like F R S X"}))
for text, want in cases:
    check(text, voice.parse_command(text, WATCHLIST), want)

# ---- Part 2: end-to-end synthetic audio ----------------------------------

print("\n— synthetic audio end-to-end (say -> whisper -> parse) —")
audio_cases = [
    ("locate five hundred shares of F R S X",
     {"cmd": "locate", "qty": 500, "symbol": "FRSX"}),
    ("quote three hundred shares of I Q S T",
     {"cmd": "locate", "qty": 300, "symbol": "IQST"}),
    ("accept", {"cmd": "accept"}),
    ("pass", {"cmd": "pass"}),
    ("inventory", {"cmd": "inventory"}),
]
with tempfile.TemporaryDirectory() as td:
    for i, (utterance, want) in enumerate(audio_cases):
        aiff = f"{td}/u{i}.aiff"
        wav = f"{td}/u{i}.wav"
        subprocess.run(["say", "-o", aiff, utterance], check=True)
        subprocess.run(["sox", aiff, "-r", "16000", "-c", "1", wav], check=True)
        text = voice.transcribe(wav)
        got = voice.parse_command(text, WATCHLIST)
        check(f'"{utterance}" (heard: {text!r})', got, want)

total = len(cases) + len(audio_cases)
print(f"\n{total - failures}/{total} passed")
sys.exit(1 if failures else 0)
