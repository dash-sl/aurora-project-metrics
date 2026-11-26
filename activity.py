"""Fetch only the public metadata needed for aggregates, using the GitHub CLI."""
import json
import subprocess
import time
from datetime import date, timedelta
from archive import atomic, encoded

OWNER, REPO = "Aurora-Viewer", "Aurora-Viewer"
REPOSITORY = 'repository(owner:"Aurora-Viewer",name:"Aurora-Viewer")'
PAGE = "pageInfo{hasNextPage endCursor}"
EVENTS = "nodes{__typename ...on ClosedEvent{createdAt} ...on ReopenedEvent{createdAt}} " + PAGE
TYPES = "itemTypes:[CLOSED_EVENT,REOPENED_EVENT]"


def query(fields, cursor=None):
    document = "query($cursor:String){" + REPOSITORY + "{" + fields + "}}"
    payload = json.dumps({"query": document, "variables": {"cursor": cursor}})
    for attempt in range(5):
        try:
            result = subprocess.run(["gh", "api", "--include", "graphql", "--input", "-"],
                                    input=payload, text=True, capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
            continue
        header, _, body = result.stdout.partition("\n\n")
        headers = {k.strip().lower(): v.strip() for line in header.splitlines()
                   for k, sep, v in [line.partition(":")] if sep}
        reply = json.loads(body) if body.strip().startswith("{") else {}
        if result.returncode == 0 and reply.get("data") and not reply.get("errors"):
            return reply["data"]["repository"]
        message = (result.stderr + str(reply.get("errors", ""))).lower()
        reset = headers.get("x-ratelimit-reset")
        if "retry-after" in headers:
            delay = int(headers["retry-after"]) + 1
        elif reset and headers.get("x-ratelimit-remaining") == "0":
            delay = max(1, int(reset) - int(time.time()) + 2)
        elif "rate limit" in message or "rate_limit" in message or " 429" in header.split("\n", 1)[0]:
            delay = 60 * (2 ** attempt)
        else:
            delay = 2 ** attempt
        if attempt == 4:
            raise RuntimeError(result.stderr.strip() or "GitHub returned an incomplete GraphQL response")
        print(f"GitHub query incomplete; retrying in {delay}s.", flush=True)
        time.sleep(delay)


def transitions(item, kind):
    connection = item["timelineItems"]
    nodes = list(connection["nodes"])
    while connection["pageInfo"]["hasNextPage"]:
        field = "issue" if kind == "i" else "pullRequest"
        more = f'{field}(number:{int(item["number"])}){{timelineItems(first:100,after:$cursor,{TYPES}){{{EVENTS}}}}}'
        connection = query(more, connection["pageInfo"]["endCursor"])[field]["timelineItems"]
        nodes.extend(connection["nodes"])
    merged = item.get("mergedAt")
    events = []
    is_open = True
    for pos, event in enumerate(nodes):
        action = "r" if event["__typename"] == "ReopenedEvent" else "c"
        stamp = event["createdAt"]
        if merged and pos == len(nodes) - 1 and action == "c":
            action, stamp = "m", merged
        if is_open == (action == "r"):
            continue  # Duplicate state notification.
        events.append([stamp[:10], action])
        is_open = action == "r"
    if merged and not any(e[1] == "m" for e in events) and is_open:
        events.append([merged[:10], "m"])
        is_open = False
    if is_open != (item["state"] == "OPEN") or bool(merged) != any(e[1] == "m" for e in events):
        raise ValueError(f'Incomplete state history for {kind} {item["number"]}')
    return events


def collect_items(previous, kind, since, resume=None):
    field = "issues" if kind == "i" else "pullRequests"
    extras = "mergedAt author{...on User{id}}" if kind == "p" else ""
    ordering = "UPDATED_AT,direction:DESC" if since else "CREATED_AT,direction:ASC"
    fields = (field + "(first:70,after:$cursor,orderBy:{field:"+ordering+"}){"
              + PAGE + " nodes{number createdAt updatedAt state " + extras
              + " timelineItems(first:40," + TYPES + "){" + EVENTS + "}}}")
    result = dict(previous) if since else {}
    cursor = None
    if resume and resume.exists():
        saved = json.loads(resume.read_bytes())
        result = saved["rows"]
        cursor = saved["cursor"]
        if not cursor:
            return result
    while True:
        connection = query(fields, cursor)[field]
        for item in connection["nodes"]:
            if since and item["updatedAt"][:10] < since:
                return result
            result[str(item["number"])] = [item["createdAt"][:10], transitions(item, kind),
                                           (item.get("author") or {}).get("id")]
        page = connection["pageInfo"]
        cursor = page["endCursor"] if page["hasNextPage"] else None
        if resume:
            atomic(resume, encoded({"rows": result, "cursor": cursor}))
        if not cursor:
            break
    return result


def inventory():
    fields = ("createdAt forkCount defaultBranchRef{name} "
              "forks(first:100,after:$cursor){nodes{nameWithOwner createdAt "
              "defaultBranchRef{name target{oid}}} " + PAGE + "}")
    forks = []
    cursor = None
    while True:
        repo = query(fields, cursor)
        forks.extend(repo["forks"]["nodes"])
        page = repo["forks"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        cursor = page["endCursor"]
    unique = {fork["nameWithOwner"]: fork for fork in forks}
    return repo["createdAt"][:10], repo["defaultBranchRef"]["name"], repo["forkCount"], list(unique.values())


def needs_full(last_full, today):
    return not last_full or date.fromisoformat(today) - date.fromisoformat(last_full) >= timedelta(days=7)
