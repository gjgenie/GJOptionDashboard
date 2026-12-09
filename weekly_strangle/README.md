# Weekly short-strangle review

The local report currently reviews the 1 and 8 December 2026 entries through the latest completed monitoring minute, capped at 15:15 IST on weekdays. It is a historical preview, not live order execution. The entry time, expiry offset, lots, stop losses and targets are configurable. Exit and re-entry rules remain undecided.

Loading the local page uses the saved full-chain snapshots only. Selecting **Update preview** recalculates using the chosen values and starts a background job if an entry or original-contract monitoring snapshot is missing. The job waits for the historical collection lock, so it cannot compete with the June–August collector. Successfully retrieved chains are atomically saved in `data/time_machine_chains/` and reused on later runs. Empty or unavailable snapshots remain missing; earlier gaps prevent a verified exit. Requests respect the existing Opstra rate-limit handling. A session error stops the job, keeps saved snapshots and reports the error in the page.

Monitoring and snapshot retrieval use 09:16–15:15 IST inclusive and deliberately exclude the 09:15 minute, based on the review preference; this is a reporting assumption, not a verified exchange close or a live order instruction.

A preview may take time when a different entry time or expiry needs many one-minute snapshots. Its progress and request count appear below the button. The job continues if the browser page is refreshed; the same tab reconnects to it. Use the local dashboard to change settings and collect missing prices. GitHub Pages recalculates using only snapshots and the cutoff included in the last export; collect new prices locally and export again to update the online report.
