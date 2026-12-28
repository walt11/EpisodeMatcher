"""Exercise network storage behavior without touching mounted media."""
import errno
import os
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

import desktop
import episode_matcher as em
import operations as ops


class NetworkMoves(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.src = self.root/"1.mkv"
        self.src.write_bytes(b"movie")
        self.dst = self.root/"CSI- Cyber (2015) - S01E01 - Kidnapping 2.0.mkv"
        self.fp = em.fingerprint(self.src)
        self.item = dict(row=1, source=str(self.src), destination=str(self.dst), fingerprint=self.fp)

    def no_links(self):
        self.enterContext(patch.object(os, "link", side_effect=OSError(errno.ENOTSUP, "No links")))
        self.enterContext(patch.object(em, "exclusive_rename", side_effect=OSError(errno.ENOTSUP, "No exclusive rename")))

    def roundtrip(self, actions):
        journal = Path(ops.apply(actions, ops.digest(actions), self.root))
        self.assertFalse(self.src.exists())
        self.assertEqual(self.dst.read_bytes(), b"movie")
        reverse = ops.reverse(journal)
        ops.apply(reverse, ops.digest(reverse), self.root, True)
        self.assertFalse(self.dst.exists())
        self.assertEqual(self.src.read_bytes(), b"movie")

    def test_mac_rename_does_not_need_links(self):
        if sys.platform != "darwin":
            self.skipTest("Darwin exclusive rename")
        with patch.object(os, "link", side_effect=AssertionError("Unexpected hard link")):
            self.roundtrip([self.item])

    def test_rename_collision_after_preflight(self):
        if sys.platform != "darwin":
            self.skipTest("Darwin exclusive rename")
        self.dst.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            em.exclusive_rename(self.src, self.dst)
        self.assertEqual(self.src.read_bytes(), b"movie")
        self.assertEqual(self.dst.read_bytes(), b"existing")

    def test_unsupported_rename_keeps_link_support(self):
        with patch.object(em, "exclusive_rename", side_effect=OSError(errno.ENOTSUP, "Unsupported")):
            self.roundtrip([self.item])

    def test_unsupported_share_requires_opt_in_and_can_undo(self):
        self.no_links()
        with self.assertRaisesRegex(ValueError, "Verified transfer"):
            ops.apply([self.item], ops.digest([self.item]), self.root)
        self.assertTrue(self.src.exists())
        self.assertFalse(self.dst.exists())
        self.roundtrip([dict(self.item, allowFallback=True)])

    def test_cross_volume_without_links(self):
        self.no_links()
        self.roundtrip([dict(self.item, copy=True)])

    def test_folder_check_cleans_up(self):
        self.no_links()
        result = desktop.command(dict(op="volume", folder=str(self.root)))
        self.assertIn("Verified transfer", result["message"])
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_no_retry_after_disconnect_or_access_error(self):
        for code in (errno.EIO, errno.EACCES, errno.ETIMEDOUT, errno.EROFS):
            with patch.object(em, "exclusive_rename", side_effect=OSError(code, "Interrupted")), patch.object(os, "link") as link:
                with self.assertRaises(OSError):
                    em.safe_move(self.src, self.dst, self.fp)
                link.assert_not_called()
                self.assertTrue(self.src.exists())
                self.assertFalse(self.dst.exists())

    def test_direct_copy_cannot_replace_existing_file(self):
        self.dst.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            ops.direct_transfer(self.src, self.dst, self.fp)
        self.assertEqual(self.dst.read_bytes(), b"existing")
        self.assertTrue(self.src.exists())

    def test_partial_copy_never_removes_original(self):
        def disconnect(reader, writer, **kwargs):
            writer.write(reader.read(2))
            raise OSError(errno.EIO, "Disconnected")
        with patch.object(ops.shutil, "copyfileobj", side_effect=disconnect), self.assertRaisesRegex(ValueError,"partial file"):
            ops.direct_transfer(self.src, self.dst, self.fp)
        self.assertEqual(self.src.read_bytes(), b"movie")
        self.assertEqual(self.dst.read_bytes(), b"mo")

    def test_bad_hash_keeps_original(self):
        with patch.object(ops, "full_hash", side_effect=[b"a",b"b"]), self.assertRaisesRegex(ValueError,"verification failed"):
            ops.direct_transfer(self.src, self.dst, self.fp)
        self.assertEqual(self.src.read_bytes(), b"movie")
