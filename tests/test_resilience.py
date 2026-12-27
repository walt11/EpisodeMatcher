import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

import desktop
import episode_matcher as em
import operations as ops


class Protection(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.src = self.root/"title.mkv"
        self.dst = self.root/"episode.mkv"
        self.src.write_bytes(b"movie")
        self.fp = em.fingerprint(self.src)
        self.item = dict(row=1, source=str(self.src), destination=str(self.dst), fingerprint=self.fp)

    def test_same_timestamp_change(self):
        self.src.write_bytes(b"other")
        os.utime(self.src, ns=(self.fp["mtime_ns"],)*2)
        with self.assertRaises(ValueError):
            ops.validate([self.item])

    def test_verified_transfer_and_undo(self):
        changes = [dict(self.item, copy=True)]
        journal = Path(ops.apply(changes, ops.digest(changes), self.root))
        self.assertFalse(self.src.exists())
        reverse = ops.reverse(journal)
        ops.apply(reverse,ops.digest(reverse),self.root,True)
        self.assertEqual(self.src.read_bytes(), b"movie")

    def test_corrupt_transfer_keeps_original(self):
        with patch.object(ops,"full_hash",side_effect=[b"a",b"b"]), self.assertRaises(ValueError):
            ops.transfer(self.src,self.dst,self.fp)
        self.assertTrue(self.src.exists())
        self.assertFalse(self.dst.exists())

    def test_transfer_collision(self):
        self.dst.write_bytes(b"other")
        with self.assertRaises(FileExistsError):
            ops.transfer(self.src,self.dst,self.fp)
        self.assertTrue(self.src.exists())
        self.assertEqual(self.dst.read_bytes(),b"other")

    def test_crash_after_move(self):
        journal=self.root/"rename-journal.jsonl"
        em.json_write(self.root/"actions.json",[self.item])
        journal.write_text(json.dumps(dict(self.item,state="intent"))+"\n{")
        os.link(self.src,self.dst)
        with self.assertRaises(ValueError):
            ops.recover(journal)
        self.src.unlink()
        actions=ops.recover(journal)
        ops.apply(actions,ops.digest(actions),self.root,True)
        self.assertEqual(self.src.read_bytes(),b"movie")

    def test_missing_share(self):
        with self.assertRaises(ValueError):
            desktop.files(dict(folder=str(self.root/"offline"),recursive=True))

    def test_legacy_fingerprint(self):
        self.fp.pop("sample")
        self.assertTrue(em.unchanged(self.src,self.fp))


class EvidenceTests(TestCase):
    def test_competing_matches(self):
        import evidence
        def row(n,score):
            return dict(id=n,status="review",reason="multiple claims",candidates=[
                dict(episode=1,score=score,unique_hits=110), dict(episode=2,score=.52,unique_hits=105)])
        rows=[row(1,.75),row(2,.85)]
        evidence.reconcile(rows)
        self.assertEqual([r["seasonSuggestion"] for r in rows],[2,1])
        self.assertTrue(all(r["status"]=="review" for r in rows))

    def test_title_contradiction(self):
        import evidence
        row=dict(source="S02E05.mkv",status="high",candidates=[dict(episode=2,unique_hits=540)])
        evidence.signals(row,[],dict(season=2))
        self.assertEqual(row["status"],"review")

    def test_maze_mapping(self):
        with patch.object(em,"request",side_effect=[dict(id=4,name="Test"),[dict(season=1,number=1,name="Pilot")]]):
            data=desktop.maze_season(4,1)
        self.assertEqual(data["episodes"][0]["title"],"Pilot")
        self.assertNotIn("tmdb_id",data)


class ServerTests(TestCase):
    def setUp(self):
        import media_servers
        self.server=media_servers
        self.q=dict(kind="Plex",url="https://library.example",section="1",op="inventory",
                    token="sensitive-placeholder",title="Test",season=1)
        from unittest.mock import Mock
        self.store=Mock()

    def test_server_rejects_plaintext_and_inline_secrets(self):
        for url in ["http://example.com","https://token@example.com","https://example.com/?token=test"]:
            with self.assertRaises(ValueError):
                self.server.configuration(dict(self.q,url=url))

    def test_inventory_dedup_and_isolation(self):
        with patch.object(self.server,"fetch",return_value=[("TEST",1,2),("TEST",1,2),("TEST",2,1),("Other",1,3)]):
            self.assertEqual(self.server.command(self.q,self.store),dict(episodes=[2]))
            self.store.set_password.assert_called_once()
            original=self.store.set_password.call_args.args[1]
            self.server.command(dict(self.q,url="https://other.example"),self.store)
            self.assertNotEqual(original,self.store.set_password.call_args.args[1])

    def test_bad_server_no_secret_leak(self):
        with patch.object(self.server,"fetch",side_effect=TimeoutError(self.q["token"])):
            with self.assertRaises(ValueError) as failure:
                self.server.command(self.q,self.store)
            self.assertNotIn(self.q["token"],str(failure.exception))
            self.store.set_password.assert_not_called()

    def test_inventory_and_refresh_requests(self):
        from unittest.mock import MagicMock
        for kind,obj,header,method in [
            ("Plex",{"MediaContainer":{"Metadata":[dict(grandparentTitle="Test",parentIndex=1,index=2)]}},"X-plex-token","GET"),
            ("Jellyfin",{"Items":[dict(SeriesName="Test",ParentIndexNumber=1,IndexNumber=2)]},"X-emby-token","POST")]:
            response=MagicMock()
            response.__enter__.return_value.read.return_value=json.dumps(obj).encode()
            with patch("urllib.request.build_opener") as opener:
                call=opener.return_value.open
                call.return_value=response
                self.assertEqual(self.server.command(dict(self.q,kind=kind),self.store)["episodes"],[2])
                req=call.call_args.args[0]
                self.assertEqual(req.get_header(header),self.q["token"])
                self.assertNotIn(self.q["token"],req.full_url)
                self.server.command(dict(self.q,kind=kind,op="refreshServer"),self.store)
                self.assertEqual(call.call_args.args[0].get_method(),method)


class BatchTests(TestCase):
    def test_performance_500_videos(self):
        import evidence
        rows=[dict(id=n,status="review",reason="review",candidates=[
            dict(episode=i,score=.95 if i==n else .25,unique_hits=100) for i in range(100)]) for n in range(500)]
        evidence.reconcile(rows)
        assigned=[row["seasonSuggestion"] for row in rows if "seasonSuggestion" in row]
        self.assertEqual(len(assigned),100)
        self.assertEqual(len(set(assigned)),100)

    def test_low_storage_blocks_copy(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as root:
            src=Path(root).resolve()/"sample.mkv"
            src.write_bytes(b"video")
            fp=em.fingerprint(src)
            fp["device"]=-1
            with patch.object(em,"unchanged",return_value=True),patch.object(ops.shutil,"disk_usage",return_value=SimpleNamespace(free=1)):
                with self.assertRaisesRegex(ValueError,"Insufficient space"):
                    ops.validate([dict(source=str(src),destination=str(src.with_name("test.mkv")),fingerprint=fp,copy=True)])
            self.assertTrue(src.exists())
