"""Snapshot public GitHub binary download counters for the two stable releases."""
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import quote
from urllib.request import urlopen

API = "https://api.github.com/repos/Aurora-Viewer/Aurora-Viewer/releases"
WEB = "https://github.com/Aurora-Viewer/Aurora-Viewer/releases/tag/"
PACKAGES = {
    "Windows": r"windows-[a-z0-9]+\.zip",
    "macOS": r"macos-[a-z0-9]+\.dmg",
    "Linux": r"linux-[a-z0-9]+\.tar\.gz",
}


def get(suffix):
    with urlopen(API + suffix, timeout=30) as response:
        return json.load(response)


def totals(release):
    tag = release["tag_name"]
    prefix = re.escape(f"Aurora-Viewer-{tag}-")
    counts = {}
    for platform, pattern in PACKAGES.items():
        matches = [asset["download_count"] for asset in release["assets"]
                   if asset["state"] == "uploaded" and re.fullmatch(prefix + pattern, asset["name"], re.I)]
        counts[platform] = sum(matches) if matches else None
    return {"tag": tag, "counts": counts}


def collect():
    current = get("/latest")
    older = []
    page = 1
    while True:
        batch = get(f"?per_page=100&page={page}")
        older.extend(r for r in batch if not r["draft"] and not r["prerelease"]
                     and r["id"] != current["id"] and r["published_at"] <= current["published_at"])
        if len(batch) < 100:
            break
        page += 1
    releases = [totals(current)]
    if older:
        releases.append(totals(max(older, key=lambda r: (r["published_at"], r["id"]))))
    return {"observed": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "releases": releases}


def load(directory):
    path = Path(directory) / "downloads.json"
    return json.loads(path.read_bytes()) if path.exists() else None


def panel(snapshot):
    if not snapshot:
        return ""
    rows = []
    for label, release in zip(("Current", "Previous"), snapshot["releases"]):
        tag = release["tag"]
        url = WEB + quote(tag, safe="")
        cells = "".join(f"<td>{count:,}</td>" if count is not None else '<td aria-label="No package">—</td>'
                        for count in (release["counts"][key] for key in PACKAGES))
        rows.append(f'<tr><th scope="row"><a href="{url}">{escape(tag)}</a> <small>{label}</small></th>{cells}</tr>')
    return ('<section class="downloads" aria-labelledby="dl-title"><h2 id="dl-title">Release downloads</h2>'
            '<table aria-labelledby="dl-title"><thead><tr><th scope="col">Stable release</th>'
            + ''.join(f'<th scope="col">{key}</th>' for key in PACKAGES)
            + '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table>'
            + '<small>Lifetime downloads · ' + escape(snapshot["observed"]) + '</small></section>')
