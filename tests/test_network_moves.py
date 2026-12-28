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

    def test_unsupported_share_never_copies_even_for_legacy_settings(self):
        self.no_links()
        with patch.object(ops, "direct_transfer", side_effect=AssertionError("copied")), \
             patch.object(ops, "full_hash", side_effect=AssertionError("hashed whole movie")), \
             patch.object(ops, "transfer", side_effect=AssertionError("transferred")):
            self.roundtrip([self.item])
            self.roundtrip([dict(self.item, allowFallback=True)])
        self.assertEqual(self.src.stat().st_ino, self.fp["inode"])

    def test_cross_volume_without_links(self):
        self.no_links()
        self.roundtrip([dict(self.item, copy=True)])

    def test_folder_check_cleans_up(self):
        self.no_links()
        result = desktop.command(dict(op="volume", folder=str(self.root)))
        self.assertIn("No media copy", result["message"])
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

    def test_existing_destination_blocks_reservation(self):
        self.dst.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            ops.reserved_rename(self.src, self.dst, self.fp)
        self.assertEqual(self.dst.read_bytes(), b"existing")
        self.assertEqual(self.src.read_bytes(), b"movie")

    def test_replaced_marker_is_left_alone(self):
        def change(path, expected):
            self.dst.write_bytes(b"another client")
            return True
        with patch.object(em,"unchanged",side_effect=change), self.assertRaisesRegex(ValueError,"reservation"):
            ops.reserved_rename(self.src,self.dst,self.fp)
        self.assertEqual(self.dst.read_bytes(),b"another client")
        self.assertEqual(self.src.read_bytes(),b"movie")

    def test_failed_rename_cleans_only_our_marker(self):
        self.no_links()
        with patch.object(os, "rename", side_effect=OSError(errno.EACCES,"denied")), self.assertRaises(OSError):
            ops.rename_in_place(self.src,self.dst,self.fp)
        self.assertFalse(self.dst.exists())
        self.assertEqual(self.src.read_bytes(),b"movie")

    def test_lost_reply_never_deletes_renamed_media(self):
        self.no_links()
        rename = os.rename
        def disconnect(*args, **kwargs):
            rename(*args, **kwargs)
            raise OSError(errno.EIO, "response lost")
        with patch.object(os,"rename",side_effect=disconnect) as call, self.assertRaisesRegex(ValueError,"response lost"):
            ops.apply([self.item],ops.digest([self.item]),self.root)
        call.assert_called_once()
        self.assertFalse(self.src.exists())
        self.assertEqual(self.dst.read_bytes(),b"movie")
        journal = next(self.root.glob("rename-*/rename-journal.jsonl"))
        restore = ops.recover(journal)
        ops.apply(restore,ops.digest(restore),self.root,True)
        self.assertEqual(self.src.read_bytes(),b"movie")

    def test_same_share_between_directories(self):
        self.no_links()
        self.dst = self.root/"Season 1"/self.dst.name
        self.roundtrip([dict(self.item, destination=str(self.dst))])

    def test_changed_source_after_reservation(self):
        self.src.write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError, "Source"):
            ops.reserved_rename(self.src,self.dst,self.fp)
        self.assertEqual(self.src.read_bytes(), b"replacement")
        self.assertFalse(self.dst.exists())
