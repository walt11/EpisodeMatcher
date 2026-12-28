"""Reload original scan results without running the matching engine."""
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

import desktop
import episode_matcher as em


class ReloadTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(desktop, "CACHE", self.root))
        self.enterContext(patch.object(em, "cmd_scan", side_effect=AssertionError("rescan")))
        self.enterContext(patch.object(em, "request", side_effect=AssertionError("network")))
        self.media = self.root/"media"
        self.media.mkdir()
        self.path = self.root/"rename-plan.json"
        self.videos = [self.media/f"{n}.mkv" for n in (1,2)]
        for n, video in enumerate(self.videos, 1):
            video.write_bytes(f"episode {n}".encode())
        data = dict(show="Example", season=1, episodes=[
            dict(episode=n, title=f"Title {n}") for n in (1,2)])
        rows = [dict(id=n, source=str(p), fingerprint=em.fingerprint(p),status="high",
                     candidates=[dict(episode=n,score=.98)]) for n,p in enumerate(self.videos, 1)]
        self.plan = dict(version=em.VERSION, input=str(self.media),output=None,metadata=data,rows=rows)
        em.json_write(self.path, self.plan)

    def call(self, op, **q):
        return desktop.command(dict(op=op,plan=str(self.path),**q))

    def rename(self, **q):
        preview = self.call("preview", **q)
        return self.call("apply", digest=preview["digest"], **q)["journal"]

    def test_failed_batch_retries_without_rescan(self):
        q = dict(selection={"1":1,"2":2})
        with patch.object(em,"safe_move",side_effect=em.UnsupportedMove("unsupported")):
            with self.assertRaisesRegex(ValueError,"unsupported"):
                self.rename(**q)
        state = self.call("reload")
        self.assertEqual(len(state["locations"]),2)
        self.rename(**q, reloadID=state["reloadID"])
        self.assertFalse(any(p.exists() for p in self.videos))
        self.assertEqual(em.json_read(self.path),self.plan)

    def test_partial_batch_only_previews_remaining_file(self):
        q = dict(selection={"1":1,"2":2})
        move = em.safe_move
        def partial(src,dst,expected):
            if src == self.videos[1]:
                raise OSError("offline")
            return move(src,dst,expected)
        with patch.object(em,"safe_move",side_effect=partial), self.assertRaisesRegex(ValueError,"offline"):
            self.rename(**q)
        state = self.call("reload")
        self.assertNotEqual(state["locations"]["1"]["source"], str(self.videos[0]))
        q["reloadID"] = state["reloadID"]
        self.assertEqual([a["row"] for a in self.call("preview",**q)["actions"]],[2])
        self.rename(**q)
        preview = self.call("preview", selection=q["selection"],reloadID=self.call("reload")["reloadID"])
        self.assertTrue(preview["noChanges"])

    def test_undo_reapply_verified_copy(self):
        with patch.object(em,"safe_move",side_effect=em.UnsupportedMove("unsupported")):
            journal = self.rename(selection={"1":1},transfer=True)
            self.rename(undo=journal)
            state = self.call("reload")
            self.assertEqual(state["locations"]["1"]["source"], str(self.videos[0]))
            self.rename(selection={"1":1},transfer=True,reloadID=state["reloadID"])
            self.assertFalse(self.videos[0].exists())

    def test_new_naming_after_move_into_library(self):
        self.path.unlink()
        em.json_write(self.path,dict(self.plan,output=str(self.root/"Library")))
        self.rename(selection={"1":1})
        state = self.call("reload")
        self.rename(selection={"1":1},pattern="{code}",reloadID=state["reloadID"])
        self.assertEqual(Path(self.call("reload")["locations"]["1"]["source"]).name,"S01E01.mkv")

    def test_missing_changed_ambiguous_excluded(self):
        self.rename(selection={"1":1})
        self.videos[0].write_bytes(b"replacement")
        state = self.call("reload")
        self.assertEqual(state["excluded"],["1.mkv"])
        self.assertEqual(list(state["locations"]),["2"])
        self.videos[1].unlink()
        with self.assertRaisesRegex(ValueError,"No saved videos"):
            self.call("reload")

    def test_change_between_reload_and_apply(self):
        q=dict(reloadID=self.call("reload")["reloadID"],selection={"1":1})
        receipt=self.call("preview",**q)
        self.videos[0].write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"Reload Matches"):
            self.call("apply",digest=receipt["digest"],**q)
        self.assertEqual(self.videos[0].read_bytes(),b"changed")

    def test_unverified_assignment_stays_blocked(self):
        with self.assertRaisesRegex(ValueError,"manual verification"):
            self.call("preview",reloadID=self.call("reload")["reloadID"],selection={"1":2})

    def test_unrecorded_move_is_not_guessed(self):
        self.videos[0].rename(self.media/"manual.mkv")
        self.assertEqual(self.call("reload")["excluded"],["1.mkv"])

    def test_torn_journal_and_link(self):
        journal = Path(self.rename(selection={"1":1}))
        with journal.open("a") as stream:
            stream.write('{"state":')
        self.assertEqual(len(self.call("reload")["locations"]),2)
        self.videos[1].unlink()
        self.videos[1].symlink_to(journal)
        self.assertEqual(self.call("reload")["excluded"],["2.mkv"])
