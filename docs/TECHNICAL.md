# GJ Option Dashboard — technical reference

## Purpose and architecture

Collect historical NIFTY option snapshots, run the GJ Index Time Machine strategy on five-minute NIFTY index candles, and show the option result in the local dashboard. Collection and the dashboard run as Python programs on the user's Mac; ChatGPT is not required to keep them running. See [PROCESS.md](PROCESS.md) for operations.

1. `capture_opstra_session.py` saves an interactive Opstra browser login in `.auth/opstra.json`. `opstra_client.py` sends authorized historical option-chain requests and handles retry and persistent rate-limit cooldown. Never expose or commit session files.
2. `collect_history.py` reads a calendar and downloads one ATM snapshot per available trading minute. `start_history_collection.py` launches it in the background. `csv_manager.py` selects the strike nearest the **spot** price, retaining both CE and PE fields. Ties select the lower strike. The saved timestamp is the requested timestamp, not a provider-certified observation time.
3. Daily files live under `data/YYYY-MM/NIFTY_ATM_YYYY-MM-DD.csv`. Monthly files such as `data/NIFTY_ATM_2026-09.csv` are refreshed after a run. `reports/history_summary_*.json` and `reports/history_missing_*.csv` show planned, saved and missing minutes; `logs/api_requests.csv` records request outcomes. Existing valid snapshots are skipped on resume; unavailable data is not invented.
4. `time_machine/strategy.py` loads and aggregates NIFTY one-minute OHLC candles from `data/index_source/` into complete five-minute bars and translates the supplied `time_machine/strategy_v4.pine`. `time_machine/service.py` runs the entire available history before filtering the entry-date range. Earlier index bars are needed for cycle state. NIFTY uses a 33-bar cycle; the generic 42-bar box label is not its cycle length.
5. `time_machine/prices.py` matches index signals to options. Index BUY means buy ATM CE or sell ATM PE; index SELL means buy ATM PE or sell ATM CE. The entry strike, expiry and option type are locked through exit. If the entry contract is no longer ATM, the saved ATM-only CSV alone may not contain its exit price. Reuse `data/time_machine_option_quotes.csv` or `data/time_machine_chains/`; if enabled, fetch the matching historical chain once and persist successful results. Do not substitute the current ATM contract.
6. `time_machine_server.py` serves the local dashboards and calls the Python services on localhost port 8765. `export_public_report.py` produces the separate static GitHub Pages reports. The weekly strangle page recalculates in the browser from exported historical snapshots; GitHub Pages cannot run Python, fetch missing Opstra data, or use the private session. Re-exporting and publishing require the user's requested scope and any applicable rights.

## Strategy and data limitations

- The displayed candle time is the five-minute bar's start; the option snapshot is requested at its close. Target fills inside a bar are approximated by the bar-close snapshot. Premiums are LTP, not verified execution prices; P&L excludes costs and slippage.
- To compare with TradingView, capture chart timeframe, symbol, time zone, settings, data source, bar timestamp convention, and any trade export. The community index feed is not independently verified against TradingView. Python–TradingView parity and Operator Mode are not established.
- On normal weekdays in the current 2026 index data, `tradingview_comparison_bars` excludes a repeated 15:15/15:20 pattern and the 15:25 bar. This inferred adjustment changes cycle counts; it is not a verified exchange rule. Special sessions remain unchanged.
- On 1 September, the adjusted BUY 10:30 and SELL 13:10 entry candle labels align with the user's screenshot. The screenshot shows a 12:20 trailing exit, while Python's local data produces a 13:00 cycle reset. The user is investigating the Pine stop calculation and accepted the Python result for now. Do not silently force either outcome. In Python the BUY trigger is about 24066.46, initial stop 24009.50, and 12:20 close 24097.65. See `time_machine/README.md` for further limitations and prior comparisons.
- Calendars and expiries must cover every requested day and be verified for the period; do not extrapolate blindly. `calendar_sep_nov_2026.csv` covers September–November, and `calendar_backtest.csv` is the report's expiry calendar. Extend both as appropriate for future ranges.
- June–August 2026 use the saved ATM snapshots and `calendar_jun_aug_2026.csv` entries in the backtest calendar. The May 2026 index candles provide warm-up. The ATM collection does not guarantee an exit price for the entry's original contract; retrieve and save missing exact-contract quotes separately.
- January–February 2026 use `calendar_jan_feb_2026.csv` and their saved ATM snapshots. December 2025 index candles provide warm-up; the calendar includes the 1 February special trading session.

## Key files

- `HISTORICAL_COLLECTION.md`: setup, collection, reporting and calendar details.
- `time_machine/README.md`: strategy, report, caches and static export details.
- `config.yaml`: collector/provider settings. `.auth/`, `data/`, `logs/`, `checkpoints/`, and local reports are generally Git-ignored; verify actual files and ignore rules before sharing.
- `tests/test_time_machine.py`: strategy, report and cache checks. Run `.venv/bin/python -m pytest -q tests/test_time_machine.py` after relevant changes.

Data coverage, running processes and saved session state change: inspect the files and logs instead of relying on a date or count in documentation.
