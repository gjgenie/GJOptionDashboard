# Implementation status

November 2026 NIFTY ATM collection is complete as an API collection pass: 6,942 valid ATM snapshots out of 7,205 planned minutes. Opstra returned no usable chain for 227 minutes, including all 80 minutes of the 8 November special session. For 36 additional snapshots Opstra returned a zero spot price; an ATM strike cannot be established. These invalid rows are excluded from the primary CSV and preserved separately for audit; a retry did not recover them. See november_2026_summary.json, november_2026_missing.csv, and november_2026_quality.json. The API did not supply a source timestamp; requested times are preserved.

The user-reviewed December verification dataset contains 1,092 ATM snapshots for 2–4 December with expiry 8 December 2026; 33 expected minutes were unavailable after retry. No strategy or backtesting engine has been implemented.
