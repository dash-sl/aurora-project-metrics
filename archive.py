"""Plain, deterministic JSON Lines and crash recovery for the two coupled data files."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def lines(rows):
    return b"".join(encoded(row) + b"\n" for row in rows)


def unpack(raw):
    if raw and not raw.endswith(b"\n"):
        raise ValueError("Truncated JSON Lines file")
    return [json.loads(line) for line in raw.splitlines()]


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        name = temp.name
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            Path(name).unlink(missing_ok=True)
            raise
    try:
        os.chmod(name, 0o644)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def digest(raw):
    return sha256(raw).hexdigest()


def read(path):
    return path.read_bytes() if path.exists() else b""


@contextmanager
def locked(work):
    work.mkdir(parents=True, exist_ok=True)
    with (work / "lock").open("a+b") as file:
        if os.name == "nt":
            import msvcrt
            if not file.tell():
                file.write(b"0")
                file.flush()
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def state_bytes(state, history):
    meta = {k: state[k] for k in ("first", "through", "lastFull", "branch")}
    rows = [{"type": "meta", "schema": 1, "historyHash": digest(history),
             "tip": state["code"]["tip"], "scope": state["code"]["version"], **meta}]
    for kind in ("i", "p"):
        for number in sorted(state[kind], key=int):
            created, events, author = state[kind][number]
            row = {"type": kind, "number": int(number), "created": created, "events": events}
            if author:
                row["author"] = author
            rows.append(row)
    for day, changes in sorted(state["code"]["days"].items()):
        rows.append({"type": "source", "date": day, "changes": changes})
    for day, people in sorted(state["members"].items()):
        if people:
            rows.append({"type": "authors", "date": day, "ids": sorted(people)})
    return lines(rows)


def load_state(raw, history):
    records = unpack(raw)
    meta = records.pop(0)
    if meta["schema"] != 1 or meta["type"] != "meta" or meta["historyHash"] != digest(history):
        raise ValueError("State and history are from different generations. Restore the matching Git commit.")
    state = {k: meta[k] for k in ("first", "through", "branch", "lastFull")}
    state.update(i={}, p={}, members={}, code={"days": {}, "version": meta["scope"], "tip": meta["tip"]})
    for row in records:
        kind = row["type"]
        if kind in ("i", "p"):
            state[kind][str(row["number"])] = [row["created"], row["events"], row.get("author")]
        elif kind == "source":
            state["code"]["days"][row["date"]] = row["changes"]
        elif kind == "authors":
            state["members"][row["date"]] = row["ids"]
        else:
            raise ValueError(f"Unrecognized state record {kind}")
    return state


NAMES = ("history.jsonl", "state.jsonl")


def recover(work, data):
    marker = work / "ready.json"
    if not marker.exists():
        return
    manifest = json.loads(marker.read_bytes())
    # The staged copies survive until both replacements have succeeded.
    for name in NAMES:
        old, new = manifest[name]
        target = data / name
        current = digest(read(target))
        if current == new:
            continue
        candidate = (work / name).read_bytes()
        if current != old or digest(candidate) != new:
            raise ValueError("Prepared data differs from disk; restore a matching generation from Git")
        if name == "history.jsonl" and not candidate.startswith(read(target)):
            raise ValueError("Recovery would change frozen history")
        atomic(target, candidate)
    marker.unlink()
    for name in NAMES:
        (work / name).unlink(missing_ok=True)


def commit(work, data, additions, state):
    previous = read(data / NAMES[0])
    history = previous + lines(additions)
    values = (history, state_bytes(state, history))
    manifest = {}
    for name, value in zip(NAMES, values):
        atomic(work / name, value)
        manifest[name] = [digest(read(data / name)), digest(value)]
    atomic(work / "ready.json", encoded(manifest))
    recover(work, data)
