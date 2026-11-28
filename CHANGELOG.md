# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); dates are America/Los_Angeles.
Real quote logs (`logs/`), keys (`.env`), personal config (`config.json`), and the Whisper
model binary (`models/`) are gitignored and never committed.

## [1.9.0] — 2026-11-28

### Added
- **Dilution Tracker ticker count** card: tickers used and the monthly limit for rating,
  instruments, cash position and float, with the reset time. Read from the account
  (`GET /v2/me/usage`, which uses no quota), so use outside the console is included.
- `GET /api/dilution/usage`.
- **Auto lookup switch** on the same card. Off: quoting a ticker makes no lookup; today's
  cached answers still show, and a **Look up** button fetches on request. Saved in
  `logs/dilution_settings.json`, so it survives restarts and applies to every device.
- `POST /api/dilution/auto` (`{"on": true|false}`).

## [1.8.1] — 2026-11-28

### Fixed
- **Spelled tickers cut short.** "A" and "I" were left out when re-joining spelled letters and
  the stray letters before them were dropped, so "locate 200 M I D D" quoted **DD** (also
  "A B C D" → BCD, "I B R X" → BRX, "M M A T" → MM). All letters now join.
- "five hundred A M C" read the "a" as part of the quantity (501 shares of MC). "a" now counts
  only in "a hundred" / "a thousand".
- Spelled tickers that are also filler words ("T O", "C A N", "O N", "A I") are now read.

### Changed
- A spelled ticker is never fuzzy-matched to the watchlist.
- Ticker pieces ("M IDD", "MI DD"), a leftover digit ("M 1 D D"), more than five spelled
  letters, or an extra word beside the ticker ("MVIS now") now answer "ticker unclear" instead
  of quoting one piece.
- `tests/test_voice.py`: 33 → 134 checks.

## [1.8.0] — 2026-11-28

### Added
- **Setup check** (`src/dt_api.py`, optional): for each ticker quoted in the web console, a
  panel shows Dilution Tracker's estimated cash and runway, float, offering ability and cash
  need. Dilutive instruments load on click. Needs `DT_API_KEY` in `.env`; mock mode uses
  invented data. Display only — it never changes the rate rules or accepts a locate.
- Optional `"dilution"` thresholds in `config.json` add pass / fail and preference labels.
- `GET /api/dilution?symbol=` and `GET /api/dilution/instruments?symbol=`.
- Quote log rows may carry a `dt` object (what was cached when the line was written), shown as
  three new columns in **Today's locates**.
- `tests/test_dilution.py`.

## [1.7.1] — 2026-11-25

### Fixed
- **Voice commands silently ignored when the default input is virtual.** With RØDE Connect
  closed, its "RØDE Connect System" input (the macOS default) sends pure silence; sox never
  started recording, Whisper got an empty file, and the console showed nothing.

### Added
- `"mic_device"` in `config.json`: CoreAudio input name passed to sox as `AUDIODEV`
  (empty = macOS default input). Used by both the web console and the terminal app.
- The console now says "Heard nothing from <mic>" / "Mic capture failed on <mic>" instead of
  showing nothing; `/api/listen` returns the mic name in those responses.

## [1.7.0] — 2026-10-30

### Added
- **Network allow-list** (`src/access.py`). Every request is checked: this Mac, private
  home-network ranges (10/8, 172.16/12, 192.168/16) and Tailscale (100.64/10,
  fd7a:115c:a1e0::/48) are served; anything else gets 403. Requests carrying Tailscale's
  `Tailscale-Funnel-Request` header (public internet via Funnel) are refused. Optional
  `"allowed_networks"` in `config.json` overrides the list. One stderr line per refused source.
- **Port hand-over.** If the port is busy, the console says who holds it ("another locate
  console") and retries every 30 s instead of exiting — ends the launchd crash loop behind
  the 230 "Address already in use" tracebacks found in `logs/console.err`.
- `CLAUDE.md` for Claude Code sessions (imports AGENTS.md; session start, deploy, money rules).
  `PROJECT-NOTE.md` (local status) is gitignored.
- `tests/test_access.py` — 18 checks.

### Changed
- `--lan` startup banner describes the allow-list instead of "anyone on this network".

## [1.6.0] — 2026-10-30

### Added
- **Sell-back lifecycle.** Sell-backs show **sell-back pending** until TradeZero's locate
  history reports them processed (sold back) or rejected/canceled (sellback failed + reason).
  New result value `SELLBACK_PENDING` (account status 48/54/81 on a negative-share row, or an
  app-acknowledged sell-back with no account record yet).
- Inventory card shows available · sell-back pending (`toBeSold`) · sold back (`sold`), and
  refreshes every 15 s.
- Report: **Sold back (processed)** tile counts only processed sell-backs; pending shares and
  failures listed underneath. Totals gain `sellback_pending`, `sellback_pending_shares`.
- Mock client queues sell-backs (48 New) and processes them after 20 s, like TradeZero.
- 8 new report tests (65 total), run on Python 3.9 and 3.13.

### Fixed
- An acknowledged sell-back was counted as sold back before TradeZero processed it.
- A sell-back pending at TradeZero kept showing the app's earlier status (e.g. the
  "sellback failed" rows written by the 1.5.1 bug).
- Pending sell-back rows are now saved too, and the latest state per request wins
  (Filled beats New), so a sell processed after midnight still settles.
- Today's summary no longer counts sell-back rows as quotes.

### Changed
- Sweep message: "Sell-back sent for N shares … TradeZero still has to process it."

## [1.5.2] — 2026-10-30

### Fixed
- **Every sell-back was reported as failed** (since 1.3.0). TradeZero answers
  `{"locateSellbackSent": "true"}`; the code checked `locateSellSent`, so successful sweeps
  logged `SELLBACK_FAILED`, spoke "failed" and showed "swept 0 shares". New
  `tz_api.sellback_ok()` reads the documented field (old name still accepted); the mock now
  returns the documented field. Found on the live account 2026-10-30 (ONEG/TNMG sweep).
- Sell-back rows now show the account's final outcome: processed → sold back, rejected
  (e.g. "16 Insufficient shares.") → sellback failed, queued → pending.
- Account-row times were left in UTC on Python 3.9 (the Mac Studio's launchd Python):
  fractions of 2 or 7 digits broke parsing. Times now convert to local time on 3.9+.
- Broker text that named the account ID was saved to `logs/platform_locates.jsonl`. Text is
  now scrubbed before saving; rows saved by 1.5.0–1.5.1 are repaired when read.

### Tests
- 14 new report checks (57 total); suite verified on Python 3.9.25 and 3.13.

## [1.5.1] — 2026-10-30

### Changed
- Removed the **Mock** filter from the cost report card (the console runs on live data).
  Filters are now Real / All; a remembered "mock" choice falls back to Real.
  `GET /api/report?mode=mock` still works for practice-mode testing.

## [1.5.0] — 2026-10-30

### Added
- **Account-wide locates.** Today's locates now merges TradeZero's `/locates/history` (today,
  all front ends) with the app's own log; locates taken in ZeroPro show tagged `ACCT`.
  Settled account rows are saved once each to `logs/platform_locates.jsonl` so multi-day
  reports keep them.
- **Posted locate money** in the cost report: locate fees, sell-back credits, overnight borrow
  and net, from the account's cash ledger (`GET /cash-transactions/start-date/{date}`,
  paginated) for the chosen period (All = 365 days).
- `tz_api.cash_transactions()`; mock client gains `locate_history()` and `cash_transactions()`
  with a sample "ZeroPro" locate (PLAT) and ledger rows.
- 17 new report tests (43 total).

### Fixed
- Today's locates and the cost report ignored locates bought outside the console
  (e.g. ONEG/TNMG in inventory with an empty table on 2026-10-30).
- Accepted tile showed "— of 0 priced" with no priced quotes; now "no priced quotes".
- Sell-back log rows now carry `quoteReqID`, so their account copy isn't double-counted.

### Known limitations
- TradeZero's locate history is same-day only; earlier account locates appear in the dollar
  totals (cash ledger) but not the request stats.
- Cash ledger entries can post a day late.

## [1.4.1] — 2026-10-30

### Fixed
- Voice commands misheard as ticker **"I"** were sent to TradeZero and came back
  "1 System error." (live log: Oct 13 and Oct 22). The parser now drops one-letter ticker
  candidates unless they are on `watchlist.txt`, and returns "ticker unclear — spell it,
  like F R S X".
- The web console no longer fails silently on an unparsed command: it speaks
  "Didn't catch that: <hint>. Try again." and shows the hint under the heard line.
- A spoken lone letter that is on the watchlist (e.g. "F") is now recognised; previously
  single letters other than A/I were dropped before matching.

### Tests
- `tests/test_voice.py`: 6 new parser cases (33 total).

## [1.4.0] — 2026-10-12

### Added
- **Locate cost report** in the web console (`#report` card) and as JSON at
  `GET /api/report?days=1|7|30|all&mode=real|mock|all` (defaults: 7 days, real).
  Totals: spend, accepted shares, accept rate over priced quotes, share-weighted average
  $/share paid, auto-rejected count and declined quote value, passed/expired/broker-rejected
  counts, sell-backs. Per-symbol table sorted by spend. Period and mode choice is remembered
  per browser (storage failures are ignored).
- `src/report.py` — pure, stdlib-only aggregation over `logs/quotes.jsonl`; no API calls.
- `tests/test_report.py` — 26 checks (totals, period and mode filters, empty log,
  malformed lines, missing file).

### Known limitations
- Spend is gross: sell-back responses carry no credit amount, so refunds are not netted.
- Log lines without a `mode` field (earliest builds) appear only under mode=all.

## [2026-10-09] — Conform to repo standard 2026-10-09

Documentation and ignore rules only; no code change, so no version bump.

### Changed
- **`AGENTS.md`** — added the `Standard: REPO-STANDARD 2026-10-09` stamp on line 2; renamed the
  gates heading to `## Verification gates`; added a staging gate and a final `repo-check.py` gate;
  replaced the pasted "What to Stage — Never Commit Blindly" block (a verbatim copy of
  `CONTRIBUTING.md`) with a link.
- **`README.md`** — split "Overview / Purpose" into `## Project Overview` and `## Purpose` (one
  technical sentence added, taken from AGENTS.md's design line); renamed "Files" to
  `## File Descriptions`; split "Known Limitations / Workarounds" into `## Known Limitations` and
  `## Workarounds`; folded "Update / Refresh Instructions" into How to Use as
  `### Update / refresh`; `Last updated` set to 2026-10-09.
- **`.gitignore`** — added `.env.*`, `!.env.example`, `.venv/`, `node_modules/` and `*.bak*`.

## [1.3.1] — 2026-08-14

### Fixed
- Voice capture failed instantly ("mic_error") under launchd autostart: launchd jobs get a
  minimal PATH without /opt/homebrew/bin, so `rec` and `whisper-cli` were never found.
  voice.py now resolves both to absolute paths (shutil.which + Homebrew fallbacks), and the
  LaunchAgent plist sets an explicit PATH. Verified by transcribing under a stripped PATH.

## [1.3.0] — 2026-08-10

### Added
- End-of-day sell-back sweep: refunds all unused locate shares in one action — console
  button + `S` hotkey (with confirm), voice ("sell back everything" / "sweep"), CLI `sweep`
  command, and `POST /api/sweep`. Per-symbol results with named failures; each sell-back
  logged to the quote history. Voice tests now 27/27.

## [1.2.0] — 2026-08-10

### Added
- `install-autostart.sh`: launchd LaunchAgent installer — console starts at login,
  auto-restarts on crash (KeepAlive verified), survives closed terminals; `--status` and
  `--uninstall` included; server flags (e.g. `--lan`) baked into the job; logs to
  `logs/console.log`.

### Fixed
- Python 3.9 compatibility (`from __future__ import annotations` across `src/`) — the
  macOS built-in python3 now works; README prerequisite corrected to 3.9+.

## [1.1.0] — 2026-08-10

### Added
- `--lan` flag for the web console: binds all interfaces so other devices on a trusted
  network (e.g. a laptop next to the trading Mac) can reach the console; startup banner
  prints the LAN URL and a security warning. Default remains localhost-only.
- README "second screen / another Mac" instructions, including the firewall prompt and the
  fact that mic + spoken read-back stay on the server Mac.

## [1.0.0] — 2026-08-10

### Added
- TradeZero locates REST client (`src/tz_api.py`): quote, poll-by-history, accept, cancel,
  inventory, sell-back — stdlib only, keys from env.
- Approval rule engine (`src/rules.py`): auto-reject ≥ $0.20/share, warn ≥ $0.10, ask below;
  thresholds config-driven; 9 boundary tests.
- Voice layer (`src/voice.py`): sox push-to-talk capture, on-device whisper.cpp transcription,
  command parser with number words, spelled-ticker merging, and watchlist fuzzy matching;
  24 tests including synthetic TTS→Whisper→parse audio.
- Terminal UI (`src/app.py`): typed or `--voice` mode, spoken read-back, 30-second accept
  countdown, `--mock` practice mode with fixed rule-band symbols.
- Web console (`src/server.py` + `web/index.html`): localhost single-page UI with mic button,
  hotkeys (Space/A/P/I), pending-quote card with countdown bar, locate inventory, today's
  locate history table with daily spend summary; brand-styled, light/dark.
- Mock client (`src/mock_api.py`) for zero-risk practice without keys.
- Key validator (`src/check_keys.py`): read-only auth + config check.
- `setup.sh`: brew deps, Whisper model download, local config creation.
- Repo docs: AGENTS.md, llms.txt, SPEC-locate-workflow.md, BUILD-PLAN.md, 9-section README,
  sample quote log.

### Known limitations
- Paper accounts reject all locate quotes by design (validated live-only workflow; see
  BUILD-PLAN findings). Push-to-talk needs tab/terminal focus. macOS only.
