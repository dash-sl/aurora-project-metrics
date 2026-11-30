"""Bootstrap, update or render the Aurora Viewer repository overview."""
import argparse
import downloads
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import shutil

from activity import collect_items, inventory, needs_full
from archive import atomic, commit, digest, encoded, load_state, locked, read, recover, unpack
from history import freeze, render, validate
from source import inspect_forks, prepare, read_code, verify_tree

HERE = Path(__file__).resolve().parent
DAY = timedelta(days=1)


def collect(previous, work, repo, reference, through, bootstrap):
    full = bootstrap or needs_full(previous.get("lastFull"), through)
    since = None if full else (date.fromisoformat(previous["through"]) - 2 * DAY).isoformat()
    first, branch, reported, forks = inventory()
    cutoff = (date.fromisoformat(through) + DAY).isoformat()
    print(f"Collecting {first} through {through} UTC", flush=True)
    with ThreadPoolExecutor(2) as pool:
        jobs = {kind: pool.submit(collect_items, previous.get(kind, {}), kind, since,
                                  work / (kind+".json") if full else None) for kind in ("i","p")}
        prepare(repo, reference)
        code = read_code(repo, branch, cutoff, previous.get("code", {}))
        if bootstrap:
            verify_tree(repo, code)
        activity = inspect_forks(repo, forks)
        items = {kind: job.result() for kind, job in jobs.items()}
    return {**items, "first": first, "through": through, "branch": branch, "code": code,
            "lastFull": through if full else previous["lastFull"],
            "members": dict(previous.get("members", {})), "forks": activity, "forkCount": reported,
            "collected": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}


def run(command, data, output, git_dir=None, reference=None):
    work = data.parent / ("."+data.name+"-work")
    with locked(work):
        recover(work, data)
        raw = read(data/"history.jsonl")
        rows = unpack(raw)
        if rows:
            validate(rows)
        today = (datetime.now(timezone.utc).date()-DAY).isoformat()
        progress = work / "collection"
        session = progress / "session.json"
        if rows and session.exists() and json.loads(session.read_bytes())["through"] <= rows[-1]["date"]:
            shutil.rmtree(progress)
        snapshot = downloads.load(data)
        if command == "render":
            members = None
            if rows and "weekToDate" not in rows[-1]["community"] and (data/"state.jsonl").exists():
                members = load_state(read(data/"state.jsonl"), raw)["members"]
            atomic(output, render(rows, HERE, members, snapshot))
            print(f"Rendered {len(rows)} archived days offline.")
            return
        if not rows and (data/"state.jsonl").exists():
            raise ValueError("Collector state exists without a matching archive")
        previous = load_state(read(data/"state.jsonl"), raw) if rows else {}
        if rows and previous["through"] != rows[-1]["date"]:
            raise ValueError("Collector cutoff differs from archive cutoff")
        refresh_downloads = command == "update" or not rows
        if refresh_downloads:
            snapshot = downloads.collect()
        if rows and (command == "bootstrap" or previous["through"] >= today):
            if refresh_downloads:
                atomic(data / "downloads.json", encoded(snapshot))
            atomic(output, render(rows, HERE, previous["members"], snapshot))
            print(f"Kept {len(rows)} frozen days through {rows[-1]['date']}. Use update for a later cutoff.")
            return
        if not rows and command == "update":
            raise ValueError("Run python3 build.py bootstrap before the first update")
        identity = digest(raw)
        if session.exists() and json.loads(session.read_bytes())["base"] != identity:
            shutil.rmtree(progress)
        progress.mkdir(exist_ok=True)
        if session.exists():
            through = json.loads(session.read_bytes())["through"]
        else:
            through = today
            atomic(session, encoded({"base":identity, "through":through}))
        # Keep the bootstrap Git store on interruption and discard it after success.
        if git_dir is None:
            repo = progress/"objects.git"
        else:
            repo = git_dir.resolve()
        state = collect(previous, progress, repo, reference, through, not rows)
        additions = freeze(state, rows)
        if not additions or additions[-1]["date"] != through:
            raise ValueError("Backfill did not reach the requested cutoff")
        page = render(rows + additions, HERE, release_snapshot=snapshot)
        commit(work, data, additions, state)
        atomic(data / "downloads.json", encoded(snapshot))
        atomic(output, page)
        shutil.rmtree(progress)
        inspected = sum(ds is not None for _, ds in state["forks"])
        print(f"Appended {len(additions)} days ({additions[0]['date']} to {through}). "
              f"{len(state['i'])} issues, {len(state['p'])} PRs inventoried. "
              f"Source {state['code']['tip']}. Forks {inspected}/{len(state['forks'])} inspected.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["bootstrap","update","render"], nargs="?")
    parser.add_argument("--render-only", action="store_true", help="Alias for render")
    parser.add_argument("--data-dir", type=Path, default=HERE/"data")
    parser.add_argument("--output", type=Path, default=HERE/"index.html")
    parser.add_argument("--git-dir", type=Path, help="Optional reusable bare Git store")
    parser.add_argument("--reference-objects", type=Path, help="Optional read-only Git object directory")
    args = parser.parse_args()
    command = args.command or ("update" if (args.data_dir/"history.jsonl").exists() else "bootstrap")
    if args.render_only:
        command = "render"
    run(command, args.data_dir.resolve(), args.output.resolve(), args.git_dir, args.reference_objects)


if __name__ == "__main__":
    main()
