import contextlib
import io
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

# Works as an overlay in the user's project and in the development subfolder.
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
import episode_matcher as em
import episode_matcher_gui as gui

META = {"show": "Example Series", "year": "2026", "season": 1, "tmdb_id": 123,
        "episodes": [{"episode": i, "title": f"Episode {i}", "runtime": 7, "tmdb_episode_id": i}
                     for i in range(1, 4)]}
PROJECT = Path(em.__file__).resolve().parent


class GuiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.folder = self.root / "Rips"
        self.folder.mkdir()
        self.plan_file = self.root / "rename-plan.json"
        self.rows = []
        for i,status in enumerate(["high","review","unmatched"],1):
            p = self.folder / f"title_t{i:02}.mkv"
            p.write_bytes(b"source")
            self.rows.append({"id":i,"source":str(p),"fingerprint":em.fingerprint(p),
                              "status":status,"reason":"test","candidates":[{"episode":i,"title":f"Episode {i}","score":.9 if status=="high" else .2,
                                                                 "method":"subtitle","unique_hits":100 if status=="high" else 0}],
                              "warnings":[]})
        self.plan = {"version":em.VERSION,"metadata":META,"input":str(self.folder),"output":None,"rows":self.rows}
        em.json_write(self.plan_file,self.plan)
        self.session = gui.ReviewSession.read(self.plan_file)

    def tearDown(self):
        self.temp.cleanup()

    def test_default_only_high_selected(self):
        self.assertEqual(self.session.selected,{1:1})
        self.assertEqual([r[0]["id"] for r in self.session.preview()],[1])

    def test_manual_approval_required_and_skip(self):
        with self.assertRaises(ValueError):
            self.session.approve(2,2,verified=False)
        self.session.approve(2,2,verified=True)
        self.assertEqual(self.session.selected,{1:1,2:2})
        self.session.skip(1)
        self.assertEqual(self.session.selected,{2:2})

    def test_high_override_requires_verification(self):
        with self.assertRaises(ValueError):
            self.session.approve(1,3)
        self.session.approve(1,3,verified=True)
        self.assertEqual(self.session.selected,{1:3})

    def test_approve_invalid_episode_or_unknown_row(self):
        for row,ep in [(9,1),(1,9)]:
            with self.assertRaises(ValueError):
                self.session.approve(row,ep,verified=True)

    def test_collision_checks_use_backend(self):
        self.session.approve(2,1,verified=True)
        with self.assertRaisesRegex(ValueError,"Conflicting"):
            self.session.preview()

    def test_fingerprint_change_blocks_rename(self):
        Path(self.rows[0]["source"]).write_text("changed")
        with self.assertRaisesRegex(ValueError,"changed"):
            self.session.preview()

    def test_plan_version_and_bad_candidate_rejected(self):
        invalid = dict(self.plan,version="0")
        with self.assertRaises(ValueError):
            gui.ReviewSession(self.plan_file,invalid)
        self.rows[0]["candidates"][0]["score"]=float("nan")
        with self.assertRaises(ValueError):
            gui.ReviewSession(self.plan_file,self.plan)

    def test_snapshot_command_explicit_selection_only(self):
        self.session.skip(1)
        self.session.approve(2,2,verified=True)
        cmd,journal=self.session.snapshot_command(PROJECT, {2:2})
        self.assertIn("--only-approved",cmd)
        self.assertIn("--execute",cmd)
        self.assertIn("2=E2",cmd)
        self.assertNotIn("1=E1",cmd)
        snapshot=Path(cmd[cmd.index("--plan")+1])
        self.assertTrue(snapshot.exists())
        self.assertFalse(journal.exists())
        self.assertEqual(em.json_read(snapshot),self.session.plan)

    def test_confirmation_selection_mutation_rejected(self):
        with self.assertRaisesRegex(ValueError,"Selection changed"):
            self.session.snapshot_command(PROJECT,{2:2})

    def test_applied_rows_not_reselected(self):
        self.session.mark_applied({1})
        self.assertFalse(self.session.selected)
        with self.assertRaises(ValueError):
            self.session.approve(1,1,verified=True)
        self.session.approve(2,1,verified=True)
        with self.assertRaisesRegex(ValueError,"already"):
            self.session.preview()

    def test_scan_args_are_dry_run_and_safe_paths(self):
        spec=gui.ScanSpec(123,1,self.folder,device="cpu",audio="off",recursive=False)
        args=spec.command(PROJECT,self.root/"cache")
        self.assertIn("--dry-run",args)
        self.assertNotIn("--execute-high",args)
        self.assertIn("--top-level-only",args)
        self.assertEqual(args[args.index("--input")+1],str(self.folder))
        self.assertEqual(args[args.index("--device")+1],"cpu")

    def test_load_scan_plan_strict_path_and_series(self):
        spec=gui.ScanSpec(123,1,self.folder)
        self.assertEqual(gui.load_scan_plan(self.plan_file,spec,self.root).selected,{1:1})
        with self.assertRaises(ValueError):
            gui.load_scan_plan(self.plan_file,gui.ScanSpec(99,1,self.folder),self.root)
        with self.assertRaises(ValueError):
            gui.load_scan_plan(self.plan_file,spec,self.root/"other")
        with self.assertRaisesRegex(ValueError,"Plex destination"):
            gui.load_scan_plan(self.plan_file,gui.ScanSpec(123,1,self.folder,output=self.root/"TV"),self.root)

    def test_optional_plex_output(self):
        output=self.root/"Plex TV"
        output.mkdir()
        spec=gui.ScanSpec(123,1,self.folder,output=output)
        args=spec.command(PROJECT,self.root/"cache")
        self.assertEqual(args[args.index("--output")+1],str(output))
        data=em.json_read(self.plan_file)
        data["output"]=str(output)
        plan=self.root/"plex"/"rename-plan.json"
        plan.parent.mkdir()
        em.json_write(plan,data)
        self.assertEqual(gui.load_scan_plan(plan,spec,self.root).selected,{1:1})

    def test_lookup_exact_and_ambiguous(self):
        data={"results":[{"id":1,"name":"Show","first_air_date":"2020-01-01"},
                         {"id":2,"name":"Show","first_air_date":"2022-01-01"}]}
        with patch.object(em,"tmdb",return_value=data):
            self.assertEqual(gui.lookup_shows("Show")[1],False)
            selected,exact=gui.lookup_shows("Show (2022)")
            self.assertTrue(exact)
            self.assertEqual(selected[0]["id"],2)
            with self.assertRaises(ValueError):
                gui.lookup_shows("Show (2001)")

    def test_saved_keys_not_override_shell(self):
        backend=Mock()
        backend.get_password.return_value=json.dumps({"TMDB_TOKEN":"stored","TMDB_API_KEY":"stored-api","OPENSUBTITLES_API_KEY":"stored-os"})
        env={"TMDB_API_KEY":"shell"}
        gui.load_api_keys(backend,env)
        self.assertEqual(env,{"TMDB_API_KEY":"shell","OPENSUBTITLES_API_KEY":"stored-os"})
        gui.save_api_keys(backend,{"TMDB_TOKEN":"new","OPENSUBTITLES_API_KEY":"new-os"},env)
        self.assertEqual(env,{"TMDB_TOKEN":"new","OPENSUBTITLES_API_KEY":"new-os"})
        self.assertEqual(backend.set_password.call_args.args[:2],(gui.SETTINGS_SERVICE,gui.SETTINGS_ACCOUNT))

    def test_account_verified_before_keychain_write(self):
        backend=Mock()
        with patch.object(em,"request",return_value={"token":"valid","base_url":"vip-api.opensubtitles.com"}) as req:
            gui.verify_and_save_account(backend,"key","user","password")
        self.assertEqual(req.call_args.args[0],"https://api.opensubtitles.com/api/v1/login")
        self.assertEqual(backend.set_password.call_args.args[:2],(em.KEYCHAIN_SERVICE,em.KEYCHAIN_ACCOUNT))
        backend.reset_mock()
        with patch.object(em,"request",side_effect=em.APIHTTPError(401)):
            with self.assertRaises(em.APIHTTPError):
                gui.verify_and_save_account(backend,"key","user","bad-password")
        backend.set_password.assert_not_called()

    def test_journal_only_marks_completed(self):
        journal=self.root/"audit.jsonl"
        journal.write_text('\n'.join(json.dumps({"row":i,"state":state}) for i,state in [(1,"intent"),(1,"renamed"),(2,"failed"),(3,"already named")])+"\n{broken")
        self.assertEqual(gui.journal_completed(journal),{1,3})

    def test_child_job_streams_and_completes(self):
        q=queue.Queue()
        command=[sys.executable,"-u","-c","print('hello'); print('Saved plan: /fake/rename-plan.json')"]
        job=gui.ChildJob(command,self.root,q,"scan")
        job.start()
        events=[]
        while True:
            event=q.get(timeout=10)
            events.append(event)
            if event[0]=="job_done":
                break
        self.assertIn(("log","hello"),events)
        self.assertEqual(events[-1],("job_done","scan",0,"/fake/rename-plan.json",False))

    def test_cancel_job(self):
        q=queue.Queue()
        command=[sys.executable,"-u","-c","import time; print('ready',flush=True); time.sleep(60)"]
        job=gui.ChildJob(command,self.root,q,"scan")
        job.start()
        self.assertEqual(q.get(timeout=10),("log","ready"))
        job.cancel()
        event=q.get(timeout=10)
        self.assertEqual(event[0:2],("job_done","scan"))
        self.assertNotEqual(event[2],0)
        self.assertTrue(event[4])

    def test_actual_approved_rename_using_child_process(self):
        self.session.approve(2,2,verified=True)
        self.session.skip(1)
        command,journal=self.session.snapshot_command(PROJECT)
        q=queue.Queue()
        job=gui.ChildJob(command,PROJECT,q,"apply")
        job.start()
        while True:
            event=q.get(timeout=15)
            if event[0]=="job_done":
                break
        self.assertEqual(event[2],0)
        self.assertTrue(Path(self.rows[0]["source"]).exists())
        self.assertFalse(Path(self.rows[1]["source"]).exists())
        self.assertTrue(Path(self.rows[2]["source"]).exists())
        self.assertEqual(gui.journal_completed(journal),{2})

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
    def test_actual_synthetic_mkv_gui_scan_and_rename(self):
        import random
        cache=self.root/"cache"
        season=cache/"tmdb-123"/"season-01"
        refs=season/"refs-en"
        refs.mkdir(parents=True)
        em.json_write(season/"season.json",META)
        real=self.root/"new-rips"; real.mkdir()
        for n in range(1,4):
            rng=random.Random(n)
            words=["alpha","bravo","charlie","delta","echo","foxtrot","golf","hotel","india","juliet","kilo","lima",
                   "mike","november","oscar","papa","quebec","romeo","sierra","tango","uniform","victor","whiskey","xray"]
            (refs/f"S01E{n:02d}.srt").write_text("1\n00:00:01,000 --> 00:05:00,000\n"+" ".join(rng.choices(words,k=450)))
        for idx,n in enumerate([3,1,2]):
            p=real/f"title_{idx}.mkv"
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","color=size=16x16:rate=1:duration=420","-i",str(refs/f"S01E{n:02d}.srt"),"-c:v","ffv1","-c:s","srt","-metadata:s:s:0","language=eng",str(p)],check=True)
        spec=gui.ScanSpec(123,1,real,device="cpu",audio="off")
        q=queue.Queue()
        gui.ChildJob(spec.command(PROJECT,cache),PROJECT,q,"scan").start()
        while True:
            evt=q.get(timeout=30)
            if evt[0]=="job_done":
                break
        self.assertEqual(evt[2],0)
        sess=gui.load_scan_plan(evt[3],spec,cache)
        self.assertEqual(sess.selected,{1:3,2:1,3:2})
        self.assertEqual(len(list(real.glob("title*"))),3)
        sess.skip(2)
        cmd,journal=sess.snapshot_command(PROJECT)
        q=queue.Queue(); gui.ChildJob(cmd,PROJECT,q,"apply").start()
        while True:
            evt=q.get(timeout=30)
            if evt[0]=="job_done":
                break
        self.assertEqual(evt[2],0)
        self.assertEqual(gui.journal_completed(journal),{1,3})
        self.assertTrue((real/"title_1.mkv").exists())


if __name__=="__main__":
    unittest.main()
