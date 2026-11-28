# TradeZero Locate Assistant

Voice-controlled short-locate quoting, rule-gated approval, and a daily locate history console
for TradeZero day traders — locates only, order execution stays in your trading platform.

## Project Overview

This tool turns the locate workflow into a hands-free loop: press a key, say *"locate 500 shares
of F R S X"*, hear the price read back aloud, and say *"accept"* or *"pass"* — all inside the
quote window. A configurable cost rule protects you from expensive borrows automatically:
quotes at or above $0.20/share are rejected before you're even asked, and anything at or above
$0.10/share carries a spoken warning. Everything runs locally on your Mac; speech never leaves
the machine, and your API keys stay in a local env file. Technically it is a stdlib-only Python
app: on-device speech (sox + whisper.cpp) → command parser → TradeZero locates REST API → rule
gate → spoken/web read-back, with every quote logged to JSONL.

## Purpose

Short sellers on TradeZero often need to locate hard-to-borrow shares in a hurry: quotes expire
in 30 seconds, and clicking through the platform while watching the tape costs time and focus.
Built by and for members of a short selling trading group — fork it, tune the thresholds, and
make it yours.

## Features

- **Voice locate quotes** — push-to-talk; spelled tickers ("F R S X"), number words ("five
  hundred"), and a daily watchlist bias recognition toward the names you actually trade.
- **Misheard-ticker guard** — a lone letter ("I", "A", "X") is treated as a mishearing, not a
  ticker: the console says "Didn't catch that: ticker unclear — spell it, like F R S X" and
  asks again instead of sending a quote. One-letter tickers still work when they are on
  `watchlist.txt`.
- **No trimmed tickers** — a spelled ticker is read exactly as spelled, A and I included
  ("M I D D" is MIDD), and is never fuzzy-matched to a watchlist name. If it arrives in pieces
  ("M IDD"), with a stray digit or word beside it, or with more than five letters, you get the
  same "ticker unclear" message and no quote is sent.
- **Rule-gated approval** — ≥ $0.20/share auto-rejects (configurable); $0.10–$0.199 asks with
  a warning; below that just asks. Nothing is ever accepted without your explicit word.
- **30-second countdown** — the accept window is visualized in the web console and enforced;
  expired quotes log as expired, never silently accepted.
- **Web console** (localhost) — mic button, hotkeys (`Space` talk, `A` accept, `P` pass,
  `I` inventory), pending-quote card, locate inventory, and a running **today's locates** table
  with per-day totals: quotes, accepts, dollars spent on borrows.
- **Locate cost report** — a console card that totals locate spend from the quote log:
  dollars spent, accepted count and accept rate, average $/share actually paid, auto-rejected
  count with the quote value declined, passed/expired counts, sell-backs, and a per-symbol
  table (requests, accepted, shares, spend, avg paid, quoted range). Period: Today / 7 days /
  30 days / All; mode: Real / All (defaults to Real, last 7 days; All adds old
  practice-mode rows). The JSON API still accepts `mode=mock`. Reads only the
  local log — no API calls, no cost. Also available as JSON at `GET /api/report`.
- **Account-wide locates** — the console reads your TradeZero account (read-only), so locates
  taken in ZeroPro or any other front end show in **Today's locates** (tagged `ACCT`) and count
  in the cost report. A sell-back's final result (sold back or rejected, e.g. "Insufficient
  shares") comes from the account, not the immediate acknowledgement. Times are shown in the
  console Mac's local time. Settled account rows are saved to `logs/platform_locates.jsonl` each day,
  so 7- and 30-day reports keep them after TradeZero's same-day history rolls over.
- **Posted locate money** — the cost report's top row reads the account's cash ledger for the
  chosen period: locate fees charged, sell-back credits, overnight borrow charges, and the net.
- **Setup check** (optional, web console) — for each ticker quoted, a panel under the quote
  shows Dilution Tracker's estimated cash position and months of runway, float, offering
  ability and cash need; dilutive instruments load on click. Set your own thresholds to add
  pass / fail and preference labels. The values are saved with the quote and shown in
  **Today's locates**. Display only: it never blocks, accepts or re-prices a locate, and the
  quote does not wait for it. Missing data reads "check manually", never pass.
- **Ticker count** (with the setup check) — a card shows distinct tickers used this month
  against your plan's limit for rating, instruments, cash position and float, and when it
  resets. It turns amber at 80% and red at the limit.
- **Auto lookup switch** — turn it off to save your monthly tickers: quotes then make no
  Dilution Tracker call, and a **Look up** button in the panel fetches only the tickers you
  choose. The setting is shared by every device and survives restarts.
- **Spoken read-back** — price per share and total cost announced via macOS speech.
- **Locate inventory + sell-back** — see held locates; sell unused shares back for credit.
- **End-of-day sweep** — one action refunds ALL unused locate shares: the console button
  ("Sell back all unused", hotkey `S`), voice (*"sell back everything"* / *"sweep"*), or the
  CLI `sweep` command. Per-symbol results reported; failures (e.g. Single Use tied to a
  short) named individually.
- **Sell-back status** — TradeZero processes sell-backs asynchronously. A sell-back shows as
  **sell-back pending** until TradeZero's locate history reports it processed (**sold back**)
  or rejected/canceled (**sellback failed**, with the reason). The inventory card shows, per
  symbol, shares available · sell-back pending (`toBeSold`) · sold back (`sold`), refreshed
  every 15 s. The report's **Sold back (processed)** tile counts only processed sell-backs and
  lists pending shares separately; credit dollars come only from the cash ledger.
- **Network allow-list** — with `--lan`, every request is checked: this Mac, private
  home-network ranges and Tailscale devices are served; everything else gets 403. Requests
  that Tailscale Funnel relays from the public internet are refused too.
- **One console at a time** — if the port is already in use (e.g. a copy started in Terminal
  while the launchd job runs), the second copy waits and takes over when the port frees,
  instead of crash-looping.
- **Mock mode** — practice the entire flow with zero risk and no API keys.
- **Terminal UI** — the same flows work in a plain CLI (`src/app.py`), typed or voice.

## File Descriptions

| File | Description |
|---|---|
| `setup.sh` | One-time install: brew deps (whisper-cpp, sox), Whisper model, local config |
| `src/server.py` | Web console server (localhost:8765) + JSON API |
| `web/index.html` | Single-page console UI (self-contained) |
| `src/app.py` | Terminal UI — typed commands or `--voice` push-to-talk |
| `src/tz_api.py` | TradeZero REST client (locate endpoints only, no dependencies) |
| `src/mock_api.py` | Offline mock client with fixed practice symbols |
| `src/rules.py` | Approval rule engine |
| `src/dt_api.py` | Dilution Tracker read-only client, daily cache and threshold labels (setup check) |
| `src/access.py` | Who may use the console: this Mac, home network, Tailscale (`allowed_networks`) |
| `src/report.py` | Locate-cost report: aggregates the quote log + account locate rows; summarizes the cash ledger |
| `src/voice.py` | Mic capture, on-device Whisper transcription, command parser |
| `src/check_keys.py` | Read-only validator for your API keys and config |
| `config.example.json` | Config template — copy to `config.json` (gitignored) |
| `.env.example` | API key template — copy to `.env` (gitignored) |
| `watchlist.txt` | Tickers the voice parser prioritizes; edit each morning |
| `tests/` | Rule-band tests, network allow-list tests, locate-cost report tests, setup check tests, synthetic TTS→Whisper→parse audio tests |
| `samples/quotes.sample.jsonl` | Example of the quote log format |
| `CLAUDE.md` | Claude Code session guide (imports AGENTS.md; deploy steps, money rules) |
| `AGENTS.md` / `llms.txt` / `SPEC-locate-workflow.md` / `BUILD-PLAN.md` | Agent + contract docs |

## How to Use

0. **Prerequisites** — macOS with [Homebrew](https://brew.sh) and Python 3.9+ (the macOS
   built-in `python3` works). If
   `brew --version` fails, install Homebrew first (asks for your Mac password):
   ```bash
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```
   then follow the installer's printed "Next steps" to add `brew` to your PATH
   (on Apple Silicon: `eval "$(/opt/homebrew/bin/brew shellenv)"`).
1. **Install**: `./setup.sh` — installs whisper-cpp and sox via Homebrew, downloads the
   ~141 MB Whisper model, and creates your local `config.json` and `.env`.
2. **Practice free** — `python3 src/server.py --mock` → open http://127.0.0.1:8765. Try the mock
   symbols: `CHEP` (0.4¢ → asks), `WARN` (12¢ → asks with warning), `EXPN` (35¢ → auto-rejects).
   Press `Space`, speak, then say "accept" or "pass" when the mic reopens. First mic use triggers
   a macOS Microphone permission prompt for your terminal app — click Allow.
3. **Get API keys** — log in at https://portal.tradezero.com/login → Enable API Trading → sign
   agreements → API Key Management → Generate. **The secret is shown exactly once.** Live
   accounts need the API Trading add-on (ProBundle/FreeBundle).
4. **Configure** — put keys in `.env`, your account ID in `config.json`, set `"mode": "real"`.
   Validate with `python3 src/check_keys.py` (read-only, spends nothing).
5. **Trade day** — edit `watchlist.txt` with the day's candidates, start the server, and quote
   by voice, hotkey, or the typed command box (`locate 500 FRSX`). Unused shares:
   *"sell back 100 FRSX"*.
6. **Second screen / another Mac** (optional) — start with `--lan`
   (`python3 src/server.py --lan`) and open `http://<trading-mac-name>.local:8765` from any
   device on your network (find the name under System Settings → General → Sharing). Approve
   the macOS firewall prompt on first run. **The mic and spoken read-back stay on the server
   Mac** — remote devices are remote controls/monitors. The console only answers this Mac,
   private home-network addresses and Tailscale devices; anything else gets `403 Forbidden`,
   and so do requests relayed from the public internet by Tailscale Funnel. Change the list
   with `"allowed_networks"` in `config.json` (CIDR strings). Port busy? Add `--port 8766`.
7. **Auto-start at login** (optional, recommended for a dedicated trading Mac) —
   `./install-autostart.sh --lan` installs a launchd LaunchAgent: the console starts at
   login, restarts if it crashes, and survives closed terminals. Any server flags you pass
   are baked in. `--status` checks it, `--uninstall` removes it; output goes to
   `logs/console.log`. If the mic fails silently afterward, grant Microphone access to
   `python3`/`Python` in System Settings → Privacy & Security.
8. **Pick the mic** (if the default input is virtual) — the console records from the macOS
   default input. A virtual input (RØDE Connect, Loopback) sends silence while its app is
   closed, so the console hears nothing. Set `"mic_device"` in `config.json` to the real
   mic's name as shown in System Settings → Sound → Input (e.g. `"RØDE NT-USB Mini"`), then
   restart the console. Empty means the macOS default.

9. **Setup check** (optional) — get a key at dilutiontracker.com → Settings → API Key (a
   Premium subscription includes a limited API plan). Put it in `.env` as `DT_API_KEY=…`, and
   optionally set thresholds in `config.json`:
   `"dilution": {"cash_runway_max_months": N, "float_preferred_max_m": N}` (months; millions of
   shares). Restart the console. Try it first without a key: `--mock` shows invented data for
   `CHEP`, `MIDD`, `WARN` and `EXPN`; any other ticker reads "not in coverage".

### Update / refresh

- **Daily:** refresh `watchlist.txt` with the day's gap-up candidates before the open.
- **History:** `logs/quotes.jsonl` accumulates every outcome; the console's table shows today,
  and the **Locate cost report** card summarizes any period (append-only JSONL, easy to analyze).
  JSON: `curl 'http://127.0.0.1:8765/api/report?days=30&mode=real'` (`days` = number or `all`;
  `mode` = `real`, `mock` or `all`).
- **Thresholds:** edit `rules` in `config.json`; changes apply on next server start.
- **Model upgrade:** drop a different ggml model into `models/` and update the path in
  `src/voice.py` if you want higher accuracy (small.en) at some speed cost.
- **Verify any change:** run the gates in `AGENTS.md` (rule tests, voice tests, mock round trips).

## Data Sources

- **TradeZero Developer API** — https://developer.tradezero.com (locates, accounts, orders,
  Read-only calls for reporting: `GET /locates/history` (today, account-wide) and
  `GET /cash-transactions/start-date/{date}` (Locate Fees, Locate & Borrow Charge).
  WebSocket streams). Base URL `https://webapi.tradezero.com` for both paper and live; your key
  pair selects the environment. Locate prices are quoted **per share**, quantities in multiples
  of 100, offers expire in **30 seconds**, rate limit 10 req/s on order endpoints.
- **Whisper model** — `ggml-base.en.bin` from the official whisper.cpp repository on Hugging
  Face (downloaded by `setup.sh`; all transcription is on-device).
- **Dilution Tracker API** (optional) — https://docs.dilutiontracker.com/v2/ at
  `https://api.dilutiontracker.com`, key sent in the `x-api-key` header. Read-only routes:
  cash position, float, dilution rating, dilutive instruments, and plan usage. Answers are cached for the day
  in `logs/dilution_cache.json` (gitignored).
- Quote history is generated locally in `logs/quotes.jsonl` (gitignored; see `samples/`).

## Known Limitations

- **Paper accounts reject every locate quote by design** (TradeZero simulates no locate
  inventory) — paper validates keys and request formatting only.
- Locates must be quoted in **multiples of 100 shares**.
- Accepting is **all-or-nothing** per quote — no partial accepts.
- "Single Use" locates (Reg SHO threshold symbols) can't be sold back after funding a short.
- Extended-hours and market-hours behavior of the locate desk isn't documented by TradeZero.
- Push-to-talk requires the browser tab (or terminal) to have focus.
- A sell-back acknowledged on a day the console wasn't polling TradeZero has no account
  record, so it stays **sell-back pending** in the history (the cash ledger still shows the
  credit).
- The allow-list trusts any device on a private home-network range; a guest on your Wi-Fi
  counts as local. Narrow `allowed_networks` (e.g. `192.168.0.0/24` plus Tailscale) if needed.
- The Funnel check relies on Tailscale's `Tailscale-Funnel-Request` header; also keep port
  8765 out of `tailscale funnel` and router port-forwarding.
- One-letter tickers (e.g. F, T, X) are ignored by voice and by the console's command box
  unless they are on `watchlist.txt` — they are usually Whisper mishearings.
- Words right next to the ticker, other than "shares", "stock", "of", "for", "please" and the
  like, make it unclear: "locate 200 MVIS now" is asked again.
- Whisper itself can lose or change a spoken letter before the parser sees it (a synthetic
  "locate five hundred A A P L" was heard as "500 APL"). "locate 500 A I" can come through as
  "500AI", which is answered with "no share quantity heard".
- Request stats show spend **before** sell-back credits; the account row shows the net, but
  TradeZero's cash ledger can post a fee or credit a day late.
- TradeZero's locate history covers the current trading day only. Account locates from days
  before this version (or days the console wasn't running) are not in the request stats —
  the account row (cash ledger) still includes their dollars.
- Log lines written before the `mode` field existed (very early builds) appear only under
  the report's **All** mode filter.
- Setup check: monthly plan limits count distinct tickers, and every ticker quoted in the web
  console uses one each for cash, float and rating. Instrument limits are the tightest.
- Setup check: Dilution Tracker covers small caps only, has no short interest route used here,
  and its cash figure is an estimate. The terminal app has no panel.
- Setup check: a quote logged before the lookup finishes has no saved values.
- macOS only (uses `say`, sox/coreaudio, Homebrew).

## Workarounds

- **Paper accounts:** test the priced flow on a live account with quote → **pass** (costs
  nothing); only *accept* spends money. Mock mode (`--mock`) simulates the full flow with fixed
  rule-band symbols.
- **100-share multiples:** the app rounds up and tells you.
- **All-or-nothing accept:** you can short less than you locate, and sell the rest back.
- **Single Use locates:** no workaround.
- **Undocumented session hours:** no workaround; expect quotes mainly during regular sessions.
- **Push-to-talk focus:** no workaround yet; a global OS-level hotkey is on the roadmap.
- **One-letter tickers:** add the symbol to `watchlist.txt`, or use the terminal UI's typed
  `locate <shares> <SYMBOL>`, which takes the symbol exactly as typed.
- **Words beside the ticker:** end the command at the ticker, or put "shares of" before it.
- **Misheard letters:** check the symbol read back before accepting; "pass" and repeat, or type
  the ticker.
- **Late ledger posts:** re-check the period the next day.
- **Past-day account locates:** use the account row; keep the console running daily so
  `logs/platform_locates.jsonl` captures them going forward.
- **Pre-`mode` log lines:** select **All** in the report's mode filter to include them.
- **Setup check limits:** open instruments only for tickers you are seriously considering.
- **Setup check gaps:** read the rest of your plan's checks on the source sites; confirm a cash
  figure that decides a trade against the filing.
- **Late lookups:** no workaround; the panel still shows the values.
- **macOS only:** no workaround.

## Build Notes

- **Zero Python dependencies** — stdlib only (urllib, http.server, threading). The only system
  deps are `whisper-cpp` and `sox` via Homebrew.
- Speech is fully on-device: sox records until ~1.4 s of silence; whisper.cpp (base.en model)
  transcribes; a deterministic parser handles number words, spelled tickers, and fuzzy watchlist
  matching. No cloud STT, no audio retention (scratch wav in `/tmp`).
- The web console is one self-contained HTML file (inline CSS/JS; Google Fonts is the only
  external reference) served by a ~250-line stdlib HTTP server. The browser never touches the
  mic — it triggers server-side listening, so the tested pipeline is identical in CLI and web.
- Safety invariant: **accept is never automated.** Auto-reject only ever saves money; accept
  always requires an explicit human answer. See `AGENTS.md` for the full contract.
- Architecture and dead-ends (including the paper-locate discovery) in `BUILD-PLAN.md`.

---
*Not affiliated with TradeZero. Trading involves risk; locate fees are real money on live
accounts. This tool never places orders and never accepts a locate without your explicit
confirmation.*

*Last updated: 2026-11-28*
