# GJ Historical Options — phase 1 prototype

This is an incomplete local collection prototype. No reference calendar, contract listings, benchmark or one-minute API timestamp verification has been established. The user supplied a screenshot of the Pro simulator showing one-minute navigation and a 09:17 snapshot. This establishes that one-minute navigation is available in that interface. The API response timestamps and their correspondence to the displayed snapshots still need to be checked; the screenshot does not establish the endpoint’s source timestamp or authorization for automated collection. No trading or backtesting is implemented.

## Setup on macOS

```sh
cd /Users/sameer/PythonProject/GJOptionDashboard
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py doctor
python -m unittest discover -s tests -v
```

Run commands from this directory. `--config path` goes before the subcommand. Never commit `.env` or sessions. A Playwright storage state can be saved privately under `.auth/` and selected with `provider.playwright_storage_state`; the collector loads only cookies scoped to the provider host. A single test and 11 minute-comparison requests succeeded using the saved session. The generic `OPSTRA_BEARER_TOKEN` environment variable is only for a bearer token explicitly provided and authorized by the provider; it does not imply Opstra supports this mechanism. Obtain authorization for automation, permissible rate and retention from Definedge before enabling requests. Set the authorization and collection flags only after confirmation. No access controls or rate limits are bypassed.

## Reference inputs

Create `calendar.csv` with every date in the requested period, including weekends and special sessions, using verified exchange information. Format example (not a complete calendar):

```csv
date,status,open,close
2026-11-20,OPEN,,
2026-11-21,CLOSED,,
```

OPEN dates use the configured normal hours unless explicit verified hours are given. Missing dates stop planning. Provide verified listings in `expiries.csv` with `listed_from,expiry,monthly` columns; include future contracts for NEAREST, NEXT and MONTHLY. Do not use guessed dates. MANUAL expiry must be independently verified. 24 November 2026 is an exchange holiday; that alone does not prove the contract listing or special-session schedule.

## Commands

```sh
python main.py plan
python main.py import-json --file sample.json --date 2026-11-20 --time 10:00 --expiry 23NOV2026
python main.py verify
python main.py benchmark --requests 20
python main.py collect --date 2026-11-20 --time 10:00
python main.py collect --date 2026-11-20
python main.py resume
python main.py retry-missing
python main.py validate
python main.py report
python main.py merge --month 2026-11
python main.py merge --month 2026-11 --compress
```

Verification and benchmarking require provider authorization and network flags. Compare their requested timestamps and response values against the Pro simulator at the same displayed minutes; the screenshot shows one-minute navigation, but does not independently establish the API mapping. Their observations alone do not establish source resolution. Collection also requires the one-minute verification flag after review of independent evidence. The cap is on unique snapshot requests, and retries create additional HTTP attempts. The three-second default is an unverified assumption, not a provider rate limit. Resume and retry-missing traverse the configured range and skip complete snapshots. After a one-day proof of concept, seek explicit approval before collecting the full month. Future ranges use `collect --start YYYY-MM-DD --end YYYY-MM-DD` with corresponding verified inputs.

Each daily CSV row represents the ATM strike nearest the spot price for one requested minute; both CE and PE fields are preserved. ATM is selected independently each minute, so the strike can change over time. ATM files use the `NIFTY_ATM_YYYY-MM-DD.csv` name, separate from any full-chain files. Response and strike fields have `meta.` and `strike.` prefixes to prevent collisions as schemas evolve. Nested values are serialized as JSON. A JSON null and an absent field both become an empty cell; `-` and zero remain distinct. Requested timestamps are not proven source timestamps. Spot is never replaced with futures; ATM is empty without spot and ties select the lower strike.

Each complete snapshot is atomically written before checkpoint update. On restart, complete CSV rows are authoritative; incomplete snapshots are replaced. Concurrent writers are unsupported. Rewriting whole daily files for each snapshot can become slow. CSV parsing does not preserve original numeric textual formatting such as trailing zeros. Validation reports explicitly indicate when calendar coverage could not be checked.

## Current limitations

The requested acceptance criteria are not yet met. Benchmark output lacks full statistics and duration estimates, minute comparisons, validation, progress monitoring and automated test coverage are incomplete, and no live connectivity, one-day run or restart demonstration has occurred. Provider approval, verified calendar and contract metadata, and independently verified one-minute source resolution are outstanding. Offline import works with legitimately obtained JSON; do not use the prototype for production collection yet.
