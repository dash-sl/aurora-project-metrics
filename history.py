"""Reconstruct visible state, then seal only previously unpublished days."""
import downloads
from base64 import b64encode
from collections import Counter, defaultdict
from datetime import date, timedelta
from archive import encoded

DAY=timedelta(days=1)
PRESETS=("weekToDate","week","month","quarter","all")
LEGACY_PRESETS=("day","week","month","quarter","all")


def iso(d): return d.isoformat()


def period(key, end, first):
    """Inclusive start and end, clipped to the first available day."""
    lo={"day":end,"weekToDate":end-end.weekday()*DAY,"week":end-6*DAY,"month":end.replace(day=1),
        "quarter":end-89*DAY,"all":first}[key]
    return max(first,lo),end,lo<first


def aggregate(state):
    first=date.fromisoformat(state["first"]); end=date.fromisoformat(state["through"])
    days={}
    for offset in range((end-first).days+1):
        key=iso(first+offset*DAY)
        days[key]={"date":key,"i":dict.fromkeys("orcm",0),"p":dict.fromkeys("orcm",0)}
    merges=[]
    counts={"i":0,"p":0}
    for kind in "ip":
        for created,events,author in state[kind].values():
            if created>end.isoformat():continue
            if created<state["first"]:
                counts[kind]+=1
            else:
                days[created][kind]["o"]+=1
            for when,action in events:
                if when<state["first"]:
                    counts[kind]+=1 if action=="r" else -1
                    if action=="m" and author:merges.append((when,author))
                elif when in days:
                    days[when][kind][action]+=1
                    if action=="m" and author:merges.append((when,author))
    sizes=Counter()
    code=state["code"]["days"]
    for when in sorted(code):
        if when < state["first"]:
            for lang,(plus,minus) in code[when].items():sizes[lang]+=plus-minus
    for when,row in days.items():
        for kind in "ip":
            flow=row[kind]
            counts[kind]+=flow["o"]+flow["r"]-flow["c"]-flow["m"]
            if counts[kind]<0 or (kind=="i" and flow["m"]):raise ValueError("Invalid end-of-day queue")
            flow["q"]=counts[kind]
        plus=minus=0
        for lang,(a,r) in code.get(when,{}).items():
            sizes[lang]+=a-r;plus+=a;minus+=r
        if any(n<0 for n in sizes.values()):raise ValueError("Negative source size")
        row["size"]=sum(sizes.values());row["add"]=plus;row["del"]=minus
        row["languages"]=dict(sorted((k,v) for k,v in sizes.items() if v))
    # Independent check against final item state at the common cutoff.
    for kind in "ip":
        count=0
        for created,events,_ in state[kind].values():
            if created<=state["through"]:
                relevant=[act for when,act in events if when<=state["through"]]
                count+=int(not relevant or relevant[-1]=="r")
        if count!=counts[kind]:raise ValueError("State history does not reconcile")
    return list(days.values()), merges


def freeze(state, previous):
    daily, merges = aggregate(state)
    members = state["members"]
    authors_by_day = defaultdict(set)
    first_merge = {}
    for day, author in merges:
        authors_by_day[day].add(author)
        first_merge[author] = min(first_merge.get(author, day), day)

    seen = {person for authors in members.values() for person in authors}
    first_counts = {row["date"]: row["firstAuthors"] for row in previous}
    total_first = sum(first_counts.values())
    last = previous[-1] if previous else None
    additions = []
    for row in daily:
        day = row["date"]
        if last and day <= last["date"]:
            continue
        high = date.fromisoformat(day)
        row["churn"] = state["code"]["days"].get(day, {})
        changes = {}
        for kind in ("i", "p"):
            flow = row[kind]
            opening = last[kind]["q"] if last else 0
            delta = flow["q"] - opening - flow["o"] - flow["r"] + flow["c"] + flow["m"]
            if delta:
                changes[kind] = delta
        prior_lang = last["languages"] if last else {}
        corrections = {}
        for lang in set(prior_lang) | set(row["languages"]) | set(row["churn"]):
            added, removed = row["churn"].get(lang, (0, 0))
            delta = row["languages"].get(lang, 0) - prior_lang.get(lang, 0) - added + removed
            if delta:
                corrections[lang] = delta
        if corrections:
            changes["languages"] = corrections
        if changes:
            if additions:
                raise ValueError("Unexpected reconciliation inside a newly collected interval")
            reasons = []
            if "i" in changes or "p" in changes:
                reasons.append("Opening queue reconciled with currently visible GitHub timelines")
            if corrections:
                reasons.append("Opening language totals reconciled with default-branch history and source scope")
            row["adjustment"] = {**changes, "reason": ". ".join(reasons)}

        people = authors_by_day[day]
        members[day] = sorted(people)
        first_counts[day] = sum(person not in seen and first_merge[person] == day for person in people)
        row["firstAuthors"] = first_counts[day]
        total_first += first_counts[day]
        seen.update(people)
        row["community"] = {}
        observed = day == state["through"]
        eligible = [ds for created, ds in state["forks"] if observed and created <= day and ds is not None]
        for preset in PRESETS:
            lo = period(preset, high, date.fromisoformat(state["first"]))[0]
            if preset == "all":
                unique, new = len(seen), total_first
            else:
                dates = [(lo + DAY * i).isoformat() for i in range((high-lo).days + 1)]
                unique = len({p for d in dates for p in members.get(d, ())})
                new = sum(first_counts.get(d, 0) for d in dates)
            forks = sum(any(lo.isoformat() <= t <= day for t in ds) for ds in eligible) if observed else None
            row["community"][preset] = [unique, new, forks, len(eligible) if observed else None]
        row["observation"] = None
        if observed:
            row["observation"] = {"at": state["collected"], "branch": state["branch"],
                                  "tip": state["code"]["tip"], "coverage": [
                                      sum(ds is not None for _, ds in state["forks"]),
                                      len(state["forks"]), state["forkCount"]]}
        last = row
        additions.append(row)
    return additions


def validate(rows):
    if not rows:
        raise ValueError("Empty archive")
    last = None
    for row in rows:
        if last and date.fromisoformat(row["date"]) != date.fromisoformat(last["date"]) + DAY:
            raise ValueError("Archive dates have a gap or duplicate")
        adjustment = row.get("adjustment", {})
        for kind in ("i", "p"):
            flow = row[kind]
            opening = last[kind]["q"] if last else 0
            if opening + flow["o"] + flow["r"] - flow["c"] - flow["m"] + adjustment.get(kind, 0) != flow["q"]:
                raise ValueError("Queue balance failed on "+row["date"])
        old = last["languages"] if last else {}
        corrections = adjustment.get("languages", {})
        for lang in set(old) | set(row["languages"]) | set(row["churn"]) | set(corrections):
            a, r = row["churn"].get(lang, (0, 0))
            if old.get(lang, 0) + a - r + corrections.get(lang, 0) != row["languages"].get(lang, 0):
                raise ValueError("Source balance failed on "+row["date"])
        if sum(v[0] for v in row["churn"].values()) != row["add"] or sum(v[1] for v in row["churn"].values()) != row["del"]:
            raise ValueError("Source churn disagrees on "+row["date"])
        if set(row["community"]) not in (set(PRESETS), set(LEGACY_PRESETS)):
            raise ValueError("Missing community ranges on "+row["date"])
        for authors, new, forks, inspected in row["community"].values():
            if not 0 <= new <= authors:
                raise ValueError("Invalid author counts on "+row["date"])
            if row["observation"] is None:
                if forks is not None or inspected is not None:
                    raise ValueError("Unobserved fork counts must be null")
            elif not 0 <= forks <= inspected <= row["observation"]["coverage"][0]:
                raise ValueError("Invalid fork coverage on "+row["date"])
        if sum(row["languages"].values()) != row["size"]:
            raise ValueError("Source totals disagree")
        last = row
    if not last["observation"]:
        raise ValueError("Final observation missing")


def dashboard_community(rows, members=None):
    """Use only exact, frozen measurements when rendering a pre-week-to-date seed."""
    last = rows[-1]
    saved = last["community"]
    if "weekToDate" in saved:
        return saved
    first = date.fromisoformat(rows[0]["date"])
    end = date.fromisoformat(last["date"])
    start = period("weekToDate", end, first)[0]
    for key in saved:
        if period(key, end, first)[0] == start:
            counts = saved[key]
            break
    else:
        # Per-day first-time authors are additive. Distinct authors and forks aren't.
        firsts = sum(r["firstAuthors"] for r in rows if r["date"] >= start.isoformat())
        authors = None
        if members is not None:
            authors = len({person for day, ids in members.items()
                           if start.isoformat() <= day <= last["date"] for person in ids})
        counts = [authors, firsts, None, saved["week"][3]]
    return {key: counts if key == "weekToDate" else saved[key] for key in PRESETS}


def render(rows, templates, members=None, release_snapshot=None):
    validate(rows)
    last = rows[-1]
    observation = last["observation"]
    # Only the selected snapshot's preset counts are needed by the UI.
    fields = ("date", "i", "p", "size", "add", "del", "languages", "adjustment")
    data = {"daily": [{k:r[k] for k in fields if k in r} for r in rows],
            "first":rows[0]["date"], "through":last["date"], "updated":observation["at"],
            "branch":observation["branch"], "forkCoverage":observation["coverage"],
            "community": dashboard_community(rows, members)}
    payload = encoded(data).decode().replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    logo = b64encode((templates / "assets" / "aurora-logo.svg").read_bytes()).decode("ascii")
    page = (templates / "overview.html").read_text().replace("__LOGO_BASE64__", logo)
    page = page.replace("__DOWNLOAD_PANEL__", downloads.panel(release_snapshot))
    app = (templates / "overview.js").read_text()
    return page.replace("/* APP */", app).replace("__AGGREGATES__", payload).encode()
