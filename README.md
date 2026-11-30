# Aurora Project Metrics

An independently maintained dashboard that tracks development of [Aurora Viewer](https://github.com/Aurora-Viewer/Aurora-Viewer) using its public GitHub history. Use it to see whether the issue backlog is growing, how many pull requests are merging, and how the codebase and contributor community change over time.

To view the dashboard offline, download [index.html](index.html) and open the saved file in a browser. The charts, date filters, and underlying figures are all in that one file.

The header compares lifetime GitHub package downloads for the current and previous stable releases. Counts sum the viewer binaries for each platform, including automatic downloads. Symbols, checksums, signatures and beta releases are excluded. A dash means no matching package was published. Counts are captured in `data/downloads.json` at the displayed UTC time and stay fixed as you change activity filters.

## Reading the dashboard

The dashboard opens on **Last 7 days**. The date below the heading is the latest complete UTC day in the snapshot. **This week** compares Monday through that date with the same weekdays one week earlier. Expand the figures table beneath the charts to see the exact counts behind a trend.

| Metric | How to read it |
| --- | --- |
| Issues and pull requests | Opened, reopened, closed, and merged are events during the selected dates. The open queue is the number still open at the end. A merged PR is counted once, separately from a PR closed without merging. |
| Project source lines | The total covers physical lines of first-party code, including shaders, tests, comments, and blank lines. Added and removed lines show churn, even when the total barely changes. |
| Merged PR authors | Each person with a PR merged during the period counts once. First-time authors had their first merge in the project during that period. |
| Forks with unique commits | A public fork counts if its default branch contains a commit dated in the period that was absent from upstream at collection. Upstream-only syncs are excluded. The denominator is the number of inspected public forks that existed by the end of the period. |

## Data and updates

The [daily workflow](.github/workflows/daily.yml) is scheduled for 11:25 Stockholm time (Europe/Stockholm). It collects through the previous UTC day, validates the archive, and publishes the standalone page to GitHub Pages. The dashboard shows the actual collection timestamp and fork inspection coverage.

[Daily history](data/history.jsonl) stores one aggregate record per UTC day. Published records stay fixed. If later evidence changes a historical queue or source balance, the next update records an adjustment and the dashboard explains it under **Coverage and counting rules**. A dash indicates an unavailable measurement.

## Reproduce or refresh locally

With Python 3.10 or later, run these commands from a checkout to test the snapshot and rebuild the page offline.

```sh
python3 -m unittest discover -v
python3 build.py render
```

To collect newly completed days, use `python3 build.py update`. Collection also requires Git 2.43 or later and an authenticated GitHub CLI with read access to the public upstream repo. To reconstruct history in a separate directory, use `python3 build.py bootstrap --data-dir backfill/data --output backfill/index.html`. Interrupted collections can be resumed with the same command.

[Collector state](data/state.jsonl) stores the item transitions, author IDs, and source changes used for incremental updates. Keep it paired with the daily history from the same commit when restoring a snapshot. The published page contains aggregate figures.

## License and attribution

The dashboard code is licensed under the GNU General Public License, version 3 or later ([LICENSE](LICENSE)). The bundled [Aurora wolf logo](https://github.com/Aurora-Viewer/Aurora-Viewer/blob/f629385ed6512e215da3d9e0d97df39f9a99fc88/assets/branding/aurora-logo.svg) comes from Aurora Viewer and is distributed unmodified under GPL-3.0-or-later. The Aurora Viewer name and logo identify the upstream project. [Upstream notices](https://github.com/Aurora-Viewer/Aurora-Viewer/blob/main/NOTICE.md) · [Trademark guidelines](https://github.com/Aurora-Viewer/Aurora-Viewer/blob/main/TRADEMARKS.md)
