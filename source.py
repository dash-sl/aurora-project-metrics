"""Default-branch source churn and public fork activity in a disposable Git store."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
import os
import re
import subprocess

UPSTREAM = "https://github.com/Aurora-Viewer/Aurora-Viewer.git"
LANGS = {".rs":"Rust", ".wgsl":"WGSL", ".glsl":"GLSL", ".vert":"GLSL", ".frag":"GLSL",
         ".comp":"GLSL", ".py":"Python", ".ps1":"PowerShell", ".sh":"Shell",
         ".cmd":"Batch", ".bat":"Batch", ".c":"C/C++", ".cpp":"C/C++", ".h":"C/C++",
         ".hpp":"C/C++", ".lsl":"LSL", ".js":"JavaScript", ".ts":"TypeScript",
         ".m":"Objective-C", ".mm":"Objective-C++", ".html":"HTML", ".css":"CSS"}
ROOTS = {"crates","blender","fuzz","scripts","packaging",".github",".claude"}
OMIT = {"vendor","vendored","third_party","third-party","generated","fixtures","node_modules"}
SCOPE_VERSION = 1


def language(path):
    p = PurePosixPath(path)
    if (p.parts[0] not in ROOTS and len(p.parts)>1) or OMIT.intersection(p.parts):
        return None
    if p.name == "VHACD.h" or ".generated." in p.name or p.name.endswith("_generated.rs"):
        return None
    return LANGS.get(p.suffix.lower())


def git(repo, *args, data=None, timeout=600):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1")
    return subprocess.run(["git", "-c","credential.helper=", "-c","core.hooksPath=/dev/null",
                           "-c","maintenance.auto=false","-c","gc.auto=0",*args],cwd=repo,
                          input=data,stdout=subprocess.PIPE,check=True,timeout=timeout,env=env).stdout


def prepare(repo, reference=None):
    repo.mkdir(exist_ok=True,parents=True)
    if not (repo/"HEAD").exists():
        git(repo,"init","--bare","--quiet")
        if reference:
            objects=Path(reference).resolve()
            if not objects.is_dir(): raise ValueError("Reference object store missing")
            (repo/"objects/info/alternates").write_text(str(objects)+"\n")
        git(repo,"remote","add","origin",UPSTREAM)
        git(repo,"config","remote.origin.promisor","true")
        git(repo,"config","remote.origin.partialclonefilter","blob:none")
    git(repo,"fetch","--quiet","--prune","--no-tags","--filter=blob:none","origin",
        "+refs/heads/*:refs/upstream/*")


def read_code(repo, branch, cutoff, previous):
    last_second = datetime.fromisoformat(cutoff+"T00:00:00+00:00") - timedelta(seconds=1)
    end = git(repo,"rev-list","--first-parent","-1","--before="+last_second.isoformat(),
              "refs/upstream/"+branch).decode().strip()
    if not end: raise ValueError("Default branch has no complete-day history")
    history=git(repo,"log","--first-parent","--reverse","--format=%H%x09%ct",end).decode().splitlines()
    dates={}
    last=""
    for line in history:
        oid,stamp=line.split()
        last=max(last,datetime.fromtimestamp(int(stamp),timezone.utc).date().isoformat())
        dates[oid]=last
    old=previous.get("tip")
    incremental=previous.get("version")==SCOPE_VERSION and old in dates
    days=previous["days"].copy() if incremental else {}
    revision=old+".."+end if incremental else end
    if not incremental or old!=end:
        args=["log","--first-parent","--diff-merges=first-parent","--no-renames","--root","-z"]
        paths=[":(icase,glob)**/*"+ext for ext in LANGS]
        paths+= [":(exclude,glob)**/"+part+"/**" for part in sorted(OMIT)]
        paths+= [":(exclude,glob)**/VHACD.h",":(exclude,glob)**/*.generated.*",":(exclude,glob)**/*_generated.rs"]
        raw=git(repo,*args,"--raw","--no-abbrev","--format=",revision,"--",*paths)
        records=iter(raw.split(b"\0")); blobs=set()
        for record in records:
            if not record.strip():continue
            next(records)  # The raw record is followed by its path.
            # numstat also visits out-of-scope text paths; prefetch only text extensions.
            for oid in record.strip().split()[2:4]:
                if oid.strip(b"0"): blobs.add(oid)
        if blobs:
            check=git(repo,"cat-file","--batch-check=%(objectname) %(objecttype)",data=b"\n".join(blobs)+b"\n")
            missing=[r.split()[0] for r in check.splitlines() if r.endswith(b" missing")]
            for offset in range(0,len(missing),512):
                git(repo,"-c","fetch.negotiationAlgorithm=noop","-c","fetch.unpackLimit=1","fetch","--quiet","--no-tags","--no-write-fetch-head","--recurse-submodules=no","--filter=blob:none",
                    "--stdin","origin",data=b"\n".join(missing[offset:offset+512])+b"\n")
        log=git(repo,*args,"--numstat","--format=@%H",revision,"--",*paths)
        on=None
        for record in log.split(b"\0"):
            record=record.lstrip(b"\n")
            if not record:continue
            if record.startswith(b"@"):
                on=dates[record[1:].decode()];continue
            added,removed,name=record.split(b"\t",2)
            lang=language(name.decode("utf-8","surrogateescape"))
            if not lang:continue
            if not added.isdigit():raise ValueError("Binary input in source scope")
            delta=days.setdefault(on,{}).setdefault(lang,[0,0])
            delta[0]+=int(added);delta[1]+=int(removed)
    return {"tip":end,"version":SCOPE_VERSION,"days":days}


def fork_days(lines, unique_upstream):
    result=set()
    for line in lines:
        stamp,oid,*parents=line.split()
        if len(parents)>1 and all(p in unique_upstream for p in parents[1:]):
            continue
        result.add(datetime.fromtimestamp(int(stamp),timezone.utc).date().isoformat())
    return sorted(result)


def inspect_forks(repo, forks):
    upstream=set(git(repo,"rev-list","--glob=refs/upstream/*").decode().splitlines())
    by_tip={}
    result=[]
    for fork in forks:
        branch=fork["defaultBranchRef"]
        tip=branch["target"]["oid"] if branch else None
        if branch is None: days=None
        elif tip in upstream: days=[]
        elif tip in by_tip: days=by_tip[tip]
        else:
            owner=fork["nameWithOwner"]
            if not re.fullmatch(r"[\w.-]+/[\w.-]+",owner) or not re.fullmatch(r"[0-9a-f]{40}",tip):
                raise ValueError("Unexpected fork reference")
            try:
                known=git(repo,"cat-file","--batch-check=%(objecttype)",data=(tip+"\n").encode())
                if known.strip()!=b"commit":
                    git(repo,"fetch","--quiet","--no-tags","--no-write-fetch-head","--filter=tree:0",
                        "https://github.com/"+owner+".git",tip,timeout=90)
                lines=git(repo,"rev-list","--timestamp","--parents",tip,"--not","--glob=refs/upstream/*").decode().splitlines()
                days=fork_days(lines,upstream)
                by_tip[tip]=days
            except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
                days=None
        result.append([fork["createdAt"][:10],days])
    return result


def verify_tree(repo, code):
    """Compare the seed's reconstructed totals with physical lines in the cutoff tree."""
    entries = {}
    for record in git(repo, "ls-tree", "-rz", code["tip"]).split(b"\0"):
        if not record:
            continue
        metadata, path = record.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        lang = language(path.decode("utf-8", "surrogateescape"))
        if lang and kind == b"blob":
            entries.setdefault(oid, []).append(lang)
    by_lang = defaultdict(int)
    ids = sorted(entries)
    for offset in range(0, len(ids), 100):
        chunk = ids[offset:offset+100]
        data = git(repo, "cat-file", "--batch", data=b"\n".join(chunk)+b"\n")
        pos = 0
        for oid in chunk:
            eol = data.index(b"\n", pos)
            header = data[pos:eol].split()
            if header[:2] != [oid, b"blob"]:
                raise ValueError("Source blob missing in cutoff tree")
            size = int(header[2])
            blob = data[eol+1:eol+1+size]
            count = blob.count(b"\n") + int(bool(blob) and not blob.endswith(b"\n"))
            for lang in entries[oid]:
                by_lang[lang] += count
            pos = eol + size + 2
    totals = defaultdict(int)
    for changes in code["days"].values():
        for lang,(added,removed) in changes.items():
            totals[lang] += added - removed
    if {k:v for k,v in by_lang.items() if v} != {k:v for k,v in totals.items() if v}:
        raise ValueError("Physical source lines disagree with reconstructed history")
