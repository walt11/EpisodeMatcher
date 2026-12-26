import collections
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import desktop
import episode_matcher as em
import evidence
import operations


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.video = self.root/"D1_t01.mkv"
        self.video.write_bytes(b"abc")
        self.sub = self.video.with_suffix(".en.srt")
        self.sub.write_text("1")
        self.meta = dict(show="Example", season=2, year="2024", tmdb_id=2,
                         episodes=[dict(episode=i,title=f"Title {i}",runtime=20) for i in (1,2)])
        self.row = dict(id=1,source=str(self.video),fingerprint=em.fingerprint(self.video),
                        status="review",candidates=[dict(episode=1,score=.8)])
        self.plan = dict(version=em.VERSION,metadata=self.meta,input=str(self.root),output=None,rows=[self.row])
        self.q = dict(plan=str(self.root/"rename-plan.json"),selection={"1":1},verified={"1":1},sidecars=True)

    def test_manual_binding(self):
        for verified in ({},{"1":2}):
            with self.assertRaises(ValueError):
                operations.preview(self.plan,dict(self.q,verified=verified))

    def test_custom_order_and_undo(self):
        actions=operations.preview(self.plan,dict(self.q,dvd="2,1",pattern="{code} {title}"))
        self.assertEqual(len(actions),2)
        journal=Path(operations.apply(actions,operations.digest(actions),self.root))
        self.assertEqual((self.root/"S02E02 Title 1.en.srt").read_text(),"1")
        self.assertFalse(self.video.exists())
        undo=operations.reverse(journal)
        operations.apply(undo,operations.digest(undo),self.root,True)
        self.assertEqual(self.video.read_bytes(),b"abc")
        self.assertTrue(self.sub.exists())
        with self.assertRaises((ValueError,OSError)):
            operations.reverse(journal)

    def test_undo_new_original_blocked(self):
        actions=operations.preview(self.plan,self.q)
        journal=Path(operations.apply(actions,operations.digest(actions),self.root))
        self.video.write_bytes(b"new")
        with self.assertRaises(ValueError):
            operations.reverse(journal)
        self.assertEqual(self.video.read_bytes(),b"new")

    def test_modified_sidecar_after_confirmation(self):
        actions=operations.preview(self.plan,self.q)
        self.sub.write_text("new data")
        new=operations.preview(self.plan,self.q)
        with self.assertRaises(ValueError):
            operations.apply(new,operations.digest(actions),self.root)
        self.assertTrue(self.video.exists())

    def test_sidecar_collision(self):
        actions=operations.preview(self.plan,self.q)
        Path(actions[1]["destination"]).touch()
        with self.assertRaises(ValueError):
            operations.preview(self.plan,self.q)

    def test_no_sidecar_by_default(self):
        self.assertEqual(len(operations.preview(self.plan,dict(self.q,sidecars=False))),1)

    def test_invalid_order_and_templates(self):
        for value in (dict(dvd="1,1"),dict(pattern="../{code}"),dict(pattern="{title}"),dict(pattern="{code.__class__}")):
            with self.assertRaises(ValueError):
                operations.preview(self.plan,dict(self.q,**value))

    def test_incomplete_journal(self):
        p=self.root/"journal"
        p.write_text('{"state":"intent"}\n')
        with self.assertRaises(ValueError):
            operations.reverse(p)

    def test_watch_subset(self):
        self.video.with_name("other.mkv").touch()
        reply=desktop.command(dict(op="watch",folder=str(self.root),recursive=True,files=[str(self.video)]))
        self.assertEqual(list(reply["files"]),[str(self.video)])

    def test_volume_probe_cleanup(self):
        before=set(self.root.iterdir())
        desktop.command(dict(op="volume",folder=str(self.root)))
        self.assertEqual(set(self.root.iterdir()),before)

    def test_checkpoint_context_and_fingerprint(self):
        folder=self.root/"refs"
        folder.mkdir()
        meta=self.root/"season.json"
        em.json_write(meta,self.meta)
        args=self.root,self.q,meta,folder
        c=desktop.Checkpoint(*args)
        c.save(self.video,self.row)
        self.assertEqual(c.read(self.video,em.fingerprint(self.video)),self.row)
        (folder/"changed.srt").touch()
        self.assertIsNone(desktop.Checkpoint(*args).read(self.video,em.fingerprint(self.video)))
        self.video.write_bytes(b"modified")
        self.assertIsNone(c.read(self.video,em.fingerprint(self.video)))

    def test_local_reference_import(self):
        ref=self.root/"S02E01.srt"
        ref.write_text(" ".join(f"term{i}" for i in range(160)))
        folder=self.root/"refs"
        folder.mkdir()
        self.assertEqual(desktop.local_refs(self.root,folder,self.meta),1)
        self.assertEqual(desktop.local_refs(self.root,folder,self.meta),0)

    def test_timed_credits(self):
        words=" ".join(["speech"]*180)
        cues,skip=evidence.subtitle_samples(f"1\n00:00:01,000 --> 00:00:02,000\nintro\n\n2\n00:05:00,000 --> 00:05:03,000\n{words}\n\n3\n00:19:56,000 --> 00:19:58,000\ncredits",1200)
        self.assertEqual((skip,cues[0][0]),(2,300))

    def test_combined(self):
        a,b=([f"topic{x}word{i}" for i in range(180)] for x in range(2))
        refs={1:[("one",em.grams(a))],2:[("two",em.grams(b))]}
        freq=collections.Counter(em.grams(a+b))
        row=dict(status="high",duration_seconds=2400,candidates=em.rank(a+b,refs,freq,self.meta,2400,"subtitle"))
        evidence.annotate(row,[(100,a),(1500,b)],refs,freq,self.meta,self.root)
        self.assertEqual(row["status"],"review")
        self.assertIn("different halves",row["reason"])

    def test_bonus(self):
        row=dict(status="high",duration_seconds=180,candidates=[dict(reference=None)])
        evidence.annotate(row,[],{}, {},self.meta,self.root)
        self.assertEqual(row["status"],"review")
        self.assertIn("bonus",row["reason"])

    def test_adaptive_audio_adds_two_windows_without_promoting_weak_evidence(self):
        from types import SimpleNamespace as Args
        import contextlib, io
        folder=self.root/"refs"
        folder.mkdir()
        for i in [1,2]:
            (folder/f"S02E0{i}.txt").write_text(" ".join(f"ref{i}token{j}" for j in range(200)))
        meta=self.root/"season.json"
        em.json_write(meta,self.meta)
        ns=Args(metadata=meta,refs=folder,input=self.root,recursive=False,output=None,model="small",
                device="auto",desktop=True,plan=self.root/"plan.json",language="en",audio="auto",sample_seconds=120)
        def transcribe(path,streams,duration,language,seconds,fractions=(.23,.50,.77),samples=None):
            for f in fractions:
                samples.append((duration*f,["no","shared","words"]))
            return ["no","shared","words"]
        with patch.object(em,"probe",return_value=(1200,[])),patch.object(em.Audio,"transcribe",side_effect=transcribe) as audio, patch.object(em.shutil,"which",return_value="ffmpeg"),contextlib.redirect_stdout(io.StringIO()):
            em.cmd_scan(ns)
        self.assertEqual(audio.call_count,2)
        self.assertEqual(audio.call_args.args[-2],(.365,.635))
        self.assertEqual(em.json_read(ns.plan)["rows"][0]["status"],"unmatched")
