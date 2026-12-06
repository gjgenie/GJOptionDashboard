# Historical NIFTY ATM collector

This command runs independently on your Mac; it does not use ChatGPT. It saves one nearest-expiry ATM row per available minute, including both CE and PE fields returned by Opstra. The saved row is the ATM strike at that minute. A backtest needing the original entry strike at a later exit must retrieve that specific contract separately; the Time Machine report already does this and caches successful chains.

## Setup and session

From the project folder:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python capture_opstra_session.py
```

Sign in in the opened browser, then press Enter in Terminal to save the session. The session file `.auth/opstra.json` is private and ignored by Git. It can expire; if the collector reports an authentication error, save a fresh session and repeat the command.

## Collect and resume

```sh
python collect_history.py --start 2026-09-01 --end 2026-10-31
```

The default is a single worker with at least 1.5 seconds between requests. It respects provider `Retry-After` and stops after persistent errors. Provider throttling can make a multi-month collection take many hours. If interrupted, run the same command: complete rows are skipped, and missing minutes are attempted again. CSV writes are atomic, and a small batch of in-flight requests may need to be retried after an interruption. A lock prevents two instances from writing at once.

To run without keeping Terminal open, start the background wrapper instead:

```sh
python start_history_collection.py --start 2026-09-01 --end 2026-10-31
```

It writes progress to `logs/history_background.log` and attempts a macOS notification when the run ends or stops. The Mac must stay on, awake and connected. Check the final coverage report: the notification says the run ended, not that every minute was available. If the provider returns HTTP 429, the client records the retry deadline in `checkpoints/opstra_rate_limit.json` so a restart does not bypass the provider's wait.

For a small check, add `--limit 20`. To review coverage without making API requests:

```sh
python collect_history.py --start 2026-09-01 --end 2026-10-31 --report-only
```

Daily files are in `data/YYYY-MM/NIFTY_ATM_YYYY-MM-DD.csv`; the program also builds `data/NIFTY_ATM_YYYY-MM.csv`. Coverage summaries and missing-minute CSVs are in `reports/`; the API request log is `logs/api_requests.csv`. Missing or invalid premium fields are counted in the summary. A missing minute is not filled with an invented price. The provider does not supply a source timestamp; the CSV's requested timestamp is retained.

## Calendar

`calendar_sep_nov_2026.csv` covers September–November 2026. The September and October normal weekdays and holidays follow [NSE's 2026 holiday circular](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf), and the weekly Tuesday expiry rule follows [NSE's derivatives circular](https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf). The 20 October holiday moves that week's expiry to 19 October; an Opstra 19 October sample was returned and saved. The existing November calendar retains its special-session entry. Always verify historical contract listings, subsequent exchange amendments, holiday changes and special sessions when preparing another period.

For other periods, supply `--calendar path/to/calendar.csv`. The calendar must include every date in the requested range, including closed days, with `date,status,open,close,expiry` columns and an expiry on each open day. The program will refuse a missing calendar date. Keep Opstra account authorization and any redistribution permissions separate from the code.
