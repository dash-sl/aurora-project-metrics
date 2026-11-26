# Aurora Project Metrics

An independently maintained dashboard for development of [Aurora Viewer](https://github.com/Aurora-Viewer/Aurora-Viewer).

Open [index.html](index.html) directly in a browser. The HTML includes its chart data and works offline. The data source is the public Aurora-Viewer/Aurora-Viewer repository. All reporting dates are complete UTC days. **Last 7 days** is the default rolling window. **This week** begins on the Monday of the cutoff week and compares the same weekdays seven days earlier. Queue and source changes use the opening balance of the selected range.

## Local setup

The repository includes a working snapshot. With Python 3.10+ you can verify and render it offline. Collecting new data also requires Git 2.43+ and an authenticated GitHub CLI with public-data read access.

```sh
python3 build.py bootstrap
python3 -m unittest discover -v
python3 build.py render
```

With an empty data directory, **bootstrap** fixes yesterday as the cutoff, pages through issues, PRs and their state-change timelines, reads default-branch source history, and inspects visible forks. It verifies the final source count against the files in the cutoff Git tree and prints coverage. It creates the two JSON Lines files and the standalone HTML. When the folder already contains a seed, bootstrap verifies it and renders it offline. To exercise an independent fresh backfill without disturbing the seed, pass both `--data-dir /path/to/empty/data` and `--output /path/to/empty/index.html`.

To keep a Git object store between runs, pass `--git-dir /path/to/dedicated-bare-store`. On first creation an optional `--reference-objects /path/to/clone/.git/objects` reuses a local clone read-only.

## Commands and storage

| Command | Behavior |
|---|---|
| `python3 build.py bootstrap` | Seed all available history once. Rerun with the same arguments to resume an interrupted seed. |
| `python3 build.py update` | Append every newly complete day. A repeat at the same cutoff regenerates the page from the existing archive. |
| `python3 build.py render` | Generate HTML offline from frozen daily figures. For older snapshots, use saved author membership when available to deduplicate week-to-date authors. An unrecoverable week-to-date fork count is shown as an em dash. `--output` chooses a destination. |

**data/history.jsonl** is authoritative. Each newline-terminated record contains a UTC date, activity and ending queue counts, physical source-line totals and churn by language, and aggregate community figures. The short activity fields are `o` opened, `r` reopened, `c` closed (unmerged for PRs), `m` merged and `q` still open. Each preset's community tuple contains distinct PR authors, first-time authors, active forks and eligible inspected forks. An observation records the actual collection timestamp, source tip, and inspected/listed/reported fork coverage. A reconstructed day without an inspection has a null observation and null fork counts. No identity is published in the HTML.

**data/state.jsonl** is working data for future runs. A metadata record binds it to the history digest. Stable records contain item numbers, UTC creation and transition dates, opaque PR-author IDs, per-day source changes and frozen author membership for distinct counts. The collector does not request titles, bodies, comments, or author names. The HTML embeds only aggregates.

The incremental collector rereads recently updated items with a two-day overlap from the last cutoff. It follows nested timeline pagination, filters repeat state notifications and counts a merge once. Every seven days it refreshes the full inventory to catch removals and transfers. Source collection walks new first-parent commits and rebuilds source history when the captured tip or source-scope version changes. The source rule in source.py covers first-party viewer code, shaders, tests and tooling, excluding assets, documentation, fixtures, generated paths and vendored code. Increase SCOPE_VERSION when changing the rule.

**Frozen days** retain their original bytes. If newer evidence changes a past queue or source balance, the first appended day records a signed adjustment with its reason. Historical openings, closures and churn keep their reported values. The page includes adjustments in balance changes and explains them in coverage details. Fork observations describe surviving default branches at inspection time. A commit qualifies by date and absence from upstream; upstream-only sync merges are excluded. Missed inspections cannot be reconstructed.

The ignored **.data-work/** directory contains a process lock, paginated backfill progress, a temporary Git store, and any pending two-file transaction. An interrupted collection can be rerun. A subsequent command finishes an interrupted replacement before reading the archive. If files are manually mixed from different generations, restore **both** JSONL files from the same Git commit.

## Daily GitHub Pages deployment

Create an empty public repository named `aurora-project-metrics` on your account. Add its clone URL with `git remote add origin <repo-url>` and run `git push -u origin main`. Enable Actions and select **Settings → Pages → Source → GitHub Actions**. If the initial deploy ran before Pages was enabled, rerun the workflow from the Actions tab. The workflow's build job needs permission to push its validated data commit to the default branch. A first push deploys the checked-in seed after verifying an offline render. Scheduled runs at 03:17 UTC and manual dispatches refresh it. A failed build leaves the last successful Pages deployment available. Only HTML goes into the Pages artifact.

Standard public-repository runners and Pages are available on GitHub Free. There is no custom token, paid cache or external service to provision. [GitHub Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage) · [GitHub Pages workflows](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)

## License and attribution

The dashboard code is licensed under the GNU General Public License, version 3 or later ([LICENSE](LICENSE)). The bundled [Aurora wolf logo](https://github.com/Aurora-Viewer/Aurora-Viewer/blob/f629385ed6512e215da3d9e0d97df39f9a99fc88/assets/branding/aurora-logo.svg) comes from Aurora Viewer and is distributed unmodified under GPL-3.0-or-later. The Aurora Viewer name and logo identify the upstream project. [Upstream notices](https://github.com/Aurora-Viewer/Aurora-Viewer/blob/main/NOTICE.md) · [Trademark guidelines](https://github.com/Aurora-Viewer/Aurora-Viewer/blob/main/TRADEMARKS.md)
