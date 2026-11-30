from contextlib import redirect_stdout
from copy import deepcopy
from datetime import date, datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import activity
import archive
import build
from history import dashboard_community, freeze, period, render, validate
from source import fork_days, language


def sample(end="2026-10-07"):
    return {"first":"2026-10-01","through":end,"lastFull":end,
            "collected":"2026-10-08 03:17 UTC","branch":"main","forkCount":3,
            "i":{"1":["2026-10-01",[["2026-10-02","c"],["2026-10-06","r"]],None]},
            "p":{"2":["2026-10-03",[["2026-10-05","m"]],"person"],
                 "3":["2026-10-06",[["2026-10-09","m"]],"person"],
                 "4":["2026-10-07",[["2026-10-09","c"]],None]},
            "code":{"tip":"tip","version":1,"days":{"2026-10-01":{"Rust":[10,0]},
                "2026-10-08":{"Rust":[2,3],"WGSL":[5,0]}}},
            "members":{}, "forks":[["2026-10-01",[]],["2026-10-02",["2026-10-07"]],
                                    ["2026-10-01",None]]}


class HistoryTests(unittest.TestCase):
    def test_seed_and_missing_observations(self):
        s=sample()
        rows=freeze(s,[])
        validate(rows)
        self.assertEqual(len(rows),7)
        self.assertTrue(all(r["observation"] is None for r in rows[:-1]))
        self.assertEqual(rows[-2]["community"]["week"],[1,1,None,None])
        self.assertEqual(rows[-1]["community"]["week"],[1,1,1,2])
        self.assertEqual(rows[-1]["observation"]["coverage"],[2,3,3])
        self.assertNotIn(b'"person"',render(rows,build.HERE))

    def test_missed_days_and_corrections(self):
        s=sample();frozen=freeze(s,[]);original=archive.lines(frozen)
        s["through"]="2026-10-10"
        del s["i"]["1"]  # Previously open, now transferred out.
        del s["p"]["2"]  # A previously published author's first PR disappears.
        s["code"]["days"]["2026-10-01"]={"Rust":[15,0]}
        new=freeze(s,frozen)
        self.assertEqual(len(new),3)
        self.assertEqual(archive.lines(frozen),original)
        self.assertEqual(new[0]["adjustment"]["i"],-1)
        self.assertEqual(new[0]["adjustment"]["languages"],{"Rust":5})
        self.assertEqual(new[0]["i"]["c"],0)
        self.assertEqual(new[0]["add"],7)
        self.assertTrue(all("adjustment" not in r for r in new[1:]))
        self.assertEqual(new[-1]["community"]["week"][:2],[1,1])
        self.assertEqual(new[1]["firstAuthors"],0)
        self.assertEqual(new[-1]["languages"],{"Rust":14,"WGSL":5})
        self.assertIsNone(new[1]["observation"])
        validate(frozen+new)
        self.assertEqual(new[-1]["p"]["q"],0)

    def test_state_and_transaction_recovery(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);data=root/"data";work=root/"work"
            s=sample();rows=freeze(s,[]);archive.commit(work,data,rows,s)
            h=data/"history.jsonl";statefile=data/"state.jsonl";old=h.read_bytes()
            restored=archive.load_state(statefile.read_bytes(),old)
            self.assertEqual(restored["p"],s["p"])
            s["through"]="2026-10-10"
            extra=freeze(s,rows)
            write=archive.atomic
            def interrupt(path,value):
                if path==statefile:raise OSError("simulated interruption")
                write(path,value)
            with patch("archive.atomic",side_effect=interrupt), self.assertRaises(OSError):
                archive.commit(work,data,extra,s)
            archive.recover(work,data)
            self.assertEqual(h.read_bytes(),old+archive.lines(extra))
            self.assertEqual(archive.load_state(statefile.read_bytes(),h.read_bytes())["through"],s["through"])
            with self.assertRaises(ValueError):archive.load_state(statefile.read_bytes(),old)

    @patch("build.downloads.collect", return_value={"observed":"test","releases":[]})
    def test_cli_freezes_seed_and_runs_offline(self, downloads_mock):
        with TemporaryDirectory() as temp, redirect_stdout(StringIO()):
            root=Path(temp);data=root/"data";out=root/"page.html";s=sample()
            s["through"]=(build.datetime.now(build.timezone.utc).date()-build.DAY).isoformat()
            with patch("build.collect",return_value=s) as fetch:
                build.run("bootstrap",data,out)
                snapshot=[p.read_bytes() for p in (data/"history.jsonl",data/"state.jsonl",out)]
                build.run("bootstrap",data,out);build.run("update",data,out)
                self.assertEqual(fetch.call_count,1)
                self.assertEqual(snapshot,[p.read_bytes() for p in (data/"history.jsonl",data/"state.jsonl",out)])
            (data/"state.jsonl").unlink()
            build.run("render",data,out)
            self.assertEqual(out.read_bytes(),snapshot[-1])

    @patch("build.downloads.collect", return_value={"observed":"test","releases":[]})
    def test_collection_failure_keeps_published_generation(self, downloads_mock):
        with TemporaryDirectory() as temp,redirect_stdout(StringIO()):
            root=Path(temp);data=root/"data";out=root/"index.html"
            with patch("build.datetime") as clock, patch("build.collect",return_value=sample()):
                clock.now.return_value=datetime(2026,10,8,3,17,tzinfo=timezone.utc)
                build.run("bootstrap",data,out)
            files=[data/"history.jsonl",data/"state.jsonl",out];old=[p.read_bytes() for p in files]
            with patch("build.datetime") as clock, patch("build.collect",side_effect=TimeoutError), self.assertRaises(TimeoutError):
                clock.now.return_value=datetime(2026,10,11,3,17,tzinfo=timezone.utc)
                build.run("update",data,out)
            self.assertEqual(old,[p.read_bytes() for p in files])

    def test_resume_page_and_timeline(self):
        item={"number":12,"createdAt":"2026-10-01","updatedAt":"2026-10-05","state":"OPEN",
              "timelineItems":{"nodes":[],"pageInfo":{"hasNextPage":False}}}
        def page(number,next_cursor):
            return {"issues":{"nodes":[dict(item,number=number)],"pageInfo":{
                "hasNextPage":bool(next_cursor),"endCursor":next_cursor}}}
        with TemporaryDirectory() as temp:
            progress=Path(temp)/"progress.json"
            with patch("activity.query",side_effect=[page(1,"next"),TimeoutError]), self.assertRaises(TimeoutError):
                activity.collect_items({},"i",None,progress)
            with patch("activity.query",return_value=page(2,None)) as fetch:
                rows=activity.collect_items({},"i",None,progress)
                self.assertEqual(fetch.call_args.args[1],"next")
                self.assertEqual(set(rows),{"1","2"})
            with patch("activity.query",side_effect=AssertionError):
                self.assertEqual(activity.collect_items({},"i",None,progress),rows)
        item.update(state="MERGED",mergedAt="2026-10-07")
        item["timelineItems"]={"pageInfo":{"hasNextPage":True,"endCursor":"cursor"},"nodes":[
            {"__typename":"ClosedEvent","createdAt":"2026-10-03"}]}
        tail={"pullRequest":{"timelineItems":{"pageInfo":{"hasNextPage":False},"nodes":[
            {"__typename":"ReopenedEvent","createdAt":"2026-10-06"},
            {"__typename":"ClosedEvent","createdAt":"2026-10-07"}]}}}
        with patch("activity.query",return_value=tail):
            self.assertEqual(activity.transitions(item,"p"),[["2026-10-03","c"],["2026-10-06","r"],["2026-10-07","m"]])

    def test_committed_generation(self):
        data = build.HERE / "data"
        history = data / "history.jsonl"
        statefile = data / "state.jsonl"
        if not history.exists() and not statefile.exists():
            self.skipTest("An empty stats repository has not been bootstrapped yet")
        raw = history.read_bytes()
        rows = archive.unpack(raw)
        state = archive.load_state(statefile.read_bytes(), raw)
        self.assertEqual(state["through"], rows[-1]["date"])
        self.assertEqual(render(rows, build.HERE, state["members"], build.downloads.load(data)), (build.HERE/"index.html").read_bytes())

    def test_release_packages_and_stable_pair(self):
        def release(version, day, beta=False):
            return {"id": day, "tag_name": version, "prerelease": beta, "draft": False,
                    "published_at": f"2026-11-{day:02}T12:00:00Z", "assets": []}

        current = release("v2", 20)
        for suffix, count in [("windows-x64.zip", 5), ("windows-arm64.zip", 3),
                              ("windows-x64-symbols.zip", 7), ("macos-arm64.dmg", 0),
                              ("linux-x64.tar.gz.sha256", 9)]:
            current["assets"].append({"state": "uploaded", "name": "Aurora-Viewer-v2-" + suffix,
                                      "download_count": count})
        previous = release("v1", 10)
        batch = [release("beta", 22, True), current, release("rc", 15, True), previous]
        with patch("downloads.get", side_effect=[current, batch]):
            result = build.downloads.collect()["releases"]
        self.assertEqual([entry["tag"] for entry in result], ["v2", "v1"])
        self.assertEqual(result[0]["counts"], {"Windows": 8, "macOS": 0, "Linux": None})

    def test_rate_limit_uses_reset_header(self):
        import subprocess
        problem = subprocess.CompletedProcess([],1,
            'HTTP/2 403 Forbidden\nx-ratelimit-remaining: 0\nx-ratelimit-reset: 120\n\n{}', 'rate limit')
        ok = subprocess.CompletedProcess([],0,'HTTP/2 200 OK\n\n{"data":{"repository":{}}}', '')
        with patch("activity.subprocess.run", side_effect=[problem,ok]), patch("activity.time.time",return_value=100), patch("activity.time.sleep") as sleep, redirect_stdout(StringIO()):
            self.assertEqual(activity.query("id"),{})
            sleep.assert_called_once_with(22)

    def test_week_to_date_boundaries_and_legacy_rows(self):
        first = date(2026, 1, 1)
        for cutoff in (date(2026,11,23), date(2026,11,25), date(2026,11,29)):
            self.assertEqual(period("weekToDate",cutoff,first)[0], date(2026,11,23))
        self.assertEqual(period("weekToDate",date(2027,1,1),first)[0], date(2026,12,28))
        state = sample()
        rows = freeze(state, [])
        current = rows[-1]["community"]["weekToDate"]
        for row in rows:
            row["community"]["day"] = row["community"].pop("weekToDate")
        validate(rows)
        compatible = dashboard_community(rows, state["members"])["weekToDate"]
        self.assertEqual(compatible[:2], current[:2])
        self.assertIsNone(compatible[2])
        self.assertEqual(compatible[3], current[3])

    def test_scope_and_presets(self):
        end=date(2026,11,25);first=date(2026,10,8)
        self.assertEqual(period("quarter",end,first),(first,end,True))
        self.assertEqual(period("week",end,first)[0],date(2026,11,19))
        self.assertEqual(language("crates/renderer/shader.wgsl"),"WGSL")
        for p in ["assets/shader.wgsl","crates/pkg/VHACD.h","blender/vendor/tool.py"]:
            self.assertIsNone(language(p))
        self.assertEqual(fork_days(["1 sync forkparent upstream"],{"upstream"}),[])


if __name__=="__main__":unittest.main()
