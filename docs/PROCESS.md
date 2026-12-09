# GJ Option Dashboard — operating process

## Collect historical data

1. Confirm the requested symbol, date range and scope. The current workflow is NIFTY, nearest-expiry ATM, one-minute snapshots, with both CE and PE fields. Check the historical trading calendar and expiry dates before a new period; follow `HISTORICAL_COLLECTION.md`.
2. If the saved Opstra login has expired, ask the account owner to run `source .venv/bin/activate` and `python capture_opstra_session.py`, sign in and press Enter. Never ask them to send credentials or session files.
3. From the project directory run `python start_history_collection.py --start YYYY-MM-DD --end YYYY-MM-DD`. Use `--calendar path/to/calendar.csv` if the default calendar does not cover the range. The Mac must stay awake and connected. For a foreground run use `collect_history.py` with the same dates.
4. Check `logs/history_background.log` and `logs/api_requests.csv`, then the coverage summary and missing-minute CSV under `reports/`. Monthly combined files are rebuilt at the end of a run. A successful run can still contain missing minutes; report counts accurately. If interrupted, rerun the same range to skip existing valid rows and retry gaps. Don't run competing collectors.
5. Respect persisted 429 cooldowns and provider responses. Authentication errors require a fresh user login; persistent network failures should be investigated, not treated as missing market data. The user previously stated that automated requests and retention were permitted and no rate limits were specified; actual provider throttling still applies.
6. Collection alone does not enable a new month in the Time Machine: add the monthly ATM files and index candles to `time_machine/service.py`, merge the matching verified collection calendar into `calendar_backtest.csv`, and provide earlier index candles for strategy warm-up. Run a saved-price backtest, report missing original-contract exits, and compare existing months before restarting the server. Retrieve missing exact-contract prices through the local dashboard when the Opstra session is valid.

## Update and use the local Time Machine

1. Confirm index candles and ATM CSVs exist for the desired period and enough earlier index history exists for warm-up. `time_machine/service.py` currently loads specific 2026 monthly files; update its inputs and `calendar_backtest.csv` when adding a period. Do not claim a period is supported until both index data and options are connected.
2. Start `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python time_machine_server.py` and open <http://127.0.0.1:8765/> on the Mac. The dashboard is local-only. After changing Python server code, restart the process and verify the page responds.
3. Select date range, trade source, option buying or selling, trailing SL, Operator Mode, buffer and fixed reward as needed. Fixed reward applies when trailing is disabled. The page initially shows saved quotes; enabling retrieval allows requests for unavailable original-contract prices. Successful quotes are persisted and reused.
4. Inspect missing premiums and exact-contract status before drawing conclusions. The table's time labels are candle starts; details show requested option snapshot times. Compare with TradingView using the same symbol, date, timeframe, inputs and bar conventions. Preserve the user's decision to investigate the 1 September trailing SL in Pine; do not change results to match a screenshot without supporting evidence.

## Sharing the reports

The GitHub Pages report is a static export, separate from the local server. Use `export_public_report.py` to generate it from saved data, review output and permissions before publishing, and never publish `.auth/` or credentials. The weekly strangle page recalculates the selected settings from the published snapshots. If an entry or monitoring snapshot is missing, fetch it locally and export and publish again; the online page cannot make Opstra calls. The Index Time Machine uses published saved combinations. See `time_machine/README.md` for options and constraints.
