import contextlib
import io
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import episode_matcher as em

META = {"show": "Synthetic Show", "year": "2026", "season": 1, "tmdb_id": 123,
        "episodes": [{"episode": i, "title": f"Episode {i}", "runtime": 7, "tmdb_episode_id": i}
                     for i in range(1, 4)]}


def unique_text(seed):
    rng = random.Random(seed)
    words = ["garden", "ladder", "planet", "crystal", "tunnel", "orange", "wooden", "lantern",
             "raven", "coffee", "window", "mountain", "sapphire", "sailor", "marble", "river",
             "forest", "violet", "mirror", "tiger", "paper", "engine", "bicycle", "jacket",
             "canvas", "bridge", "island", "clock", "meadow", "cloud", "rabbit", "copper"]
    return " ".join(rng.choices(words, k=420))


class MatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.refs = self.root / "refs"
        self.refs.mkdir()
        self.media = self.root / "media"
        self.media.mkdir()
        self.meta = self.root / "season.json"
        em.json_write(self.meta, META)
        for n in range(1, 4):
            (self.refs / f"S01E{n:02d}.srt").write_text("1\n00:00:01,000 --> 00:05:00,000\n" + unique_text(n))
    def tearDown(self):
        self.tmp.cleanup()

    def ranked(self, n, method="subtitle"):
        refs, df = em.reference_index(self.refs, META)
        return em.rank(em.subtitle_tokens(unique_text(n)), refs, df, META, 420, method)

    def make_plan(self, statuses=("high", "review", "unmatched")):
        rows = []
        for i, status in enumerate(statuses, 1):
            p = self.media / f"title_t{i:02d}.mkv"
            p.write_bytes(f"fake-{i}".encode())
            rows.append({"id": i, "source": str(p), "fingerprint": em.fingerprint(p),
                         "status": status, "candidates": self.ranked(i), "reason": "test"})
        return {"version": em.VERSION, "metadata": META, "input": str(self.media), "output": None, "rows": rows}

    def setup_automatic(self):
        cache = self.root / "cache"
        season = cache / "tmdb-123" / "season-01"
        season.mkdir(parents=True)
        em.json_write(season / "season.json", META)
        shutil.copytree(self.refs, season / "refs-en")
        return cache

    def test_automatic_exact_show_selection(self):
        with patch.object(em, "tmdb", return_value={"results": [
            {"id": 9, "name": "Other Show", "first_air_date": "2020-01-01"},
            {"id": 123, "name": "Synthetic Show", "first_air_date": "2026-01-01"}
        ]}):
            self.assertEqual(em.choose_show("Synthetic Show", False)["id"], 123)
            self.assertEqual(em.choose_show("Synthetic Show (2026)", False)["id"], 123)

    def test_automatic_ambiguous_show_requires_selection(self):
        with patch.object(em, "tmdb", return_value={"results": [
            {"id": 1, "name": "Synthetic Show", "first_air_date": "2020-01-01"},
            {"id": 2, "name": "Synthetic Show", "first_air_date": "2006-01-01"}
        ]}), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(ValueError):
                em.choose_show("Synthetic Show", False)
            with patch("builtins.input", return_value="2"):
                self.assertEqual(em.choose_show("Synthetic Show", True)["id"], 2)

    def test_complete_cache_skips_api_and_login(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(em, "request") as req:
            with contextlib.redirect_stdout(io.StringIO()):
                em.cmd_fetch(em.argparse.Namespace(metadata=self.meta, refs=self.refs, variants=1, language="en"))
            req.assert_not_called()

    def test_finder_escaped_folder_path(self):
        folder = self.root / "Season One"
        folder.mkdir()
        self.assertEqual(em.parse_folder_input(str(folder).replace(" ", "\\ ")), folder)

    def test_automatic_dry_run_and_high_only(self):
        cache = self.setup_automatic()
        plan = self.make_plan(("high", "review", "unmatched"))
        def fake_scan(a):
            em.json_write(a.plan, plan)
        args = ["run", "--show-id", "123", "--season", "1", "--input", str(self.media),
                "--cache-dir", str(cache)]
        with patch.object(em, "cmd_scan", side_effect=fake_scan), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(args + ["--dry-run"]), 0)
            self.assertTrue(all(Path(r["source"]).exists() for r in plan["rows"]))
            self.assertEqual(em.main(args + ["--execute-high"]), 0)
        self.assertFalse(Path(plan["rows"][0]["source"]).exists())
        self.assertTrue(Path(plan["rows"][1]["source"]).exists())
        self.assertTrue(Path(plan["rows"][2]["source"]).exists())
        self.assertEqual(len(list(cache.rglob("rename-plan.json"))), 2)

    def test_automatic_interactive_defaults_to_no_rename(self):
        cache = self.setup_automatic()
        plan = self.make_plan(("high", "review", "unmatched"))
        def fake_scan(a):
            em.json_write(a.plan, plan)
        args = ["run", "--show-id", "123", "--season", "1", "--input", str(self.media),
                "--cache-dir", str(cache)]
        with patch.object(em, "cmd_scan", side_effect=fake_scan), patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", side_effect=["", ""]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(args), 0)
        self.assertTrue(all(Path(r["source"]).exists() for r in plan["rows"]))

    def test_automatic_individual_review(self):
        cache = self.setup_automatic()
        plan = self.make_plan(("high", "review", "unmatched"))
        def fake_scan(a):
            em.json_write(a.plan, plan)
        args = ["run", "--show-id", "123", "--season", "1", "--input", str(self.media),
                "--cache-dir", str(cache)]
        with patch.object(em, "cmd_scan", side_effect=fake_scan), patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", side_effect=["y", "2", "", "y"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(args), 0)
        self.assertFalse(Path(plan["rows"][0]["source"]).exists())
        self.assertFalse(Path(plan["rows"][1]["source"]).exists())
        self.assertTrue(Path(plan["rows"][2]["source"]).exists())

    def test_keychain_login_saved_and_reused(self):
        from unittest.mock import Mock
        backend = Mock()
        backend.get_password.return_value = None
        success = {"token": "fake-token", "base_url": "api.opensubtitles.com"}
        with patch.dict(os.environ, {}, clear=True), patch.object(em, "mac_keychain", return_value=backend), patch.object(sys.stdin, "isatty", return_value=True), patch.object(em, "request", return_value=success) as req, patch("builtins.input", return_value="test-user") as prompt, patch.object(em.getpass, "getpass", return_value="test-password") as pw, contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(em.opensubtitles_session({})[1], "fake-token")
            secret = backend.set_password.call_args.args[2]
            self.assertEqual(json.loads(secret), {"username": "test-user", "password": "test-password"})
            backend.get_password.return_value = secret
            self.assertEqual(em.opensubtitles_session({})[1], "fake-token")
            self.assertEqual(prompt.call_count, 1)
            self.assertEqual(pw.call_count, 1)
            self.assertEqual(backend.set_password.call_count, 1)
            self.assertEqual(req.call_count, 2)
            self.assertNotIn("test-password", printed.getvalue())

    def test_bad_login_never_saved(self):
        from unittest.mock import Mock
        backend = Mock()
        backend.get_password.return_value = None
        with patch.dict(os.environ, {}, clear=True), patch.object(em, "mac_keychain", return_value=backend), patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value="test-user"), patch.object(em.getpass, "getpass", return_value="bad"), patch.object(em, "request", side_effect=em.APIHTTPError(401)):
            with self.assertRaises(em.APIHTTPError):
                em.opensubtitles_session({})
        backend.set_password.assert_not_called()

    def test_environment_login_does_not_touch_keychain(self):
        with patch.dict(os.environ, {"OPENSUBTITLES_USERNAME": "user", "OPENSUBTITLES_PASSWORD": "password"}, clear=True), patch.object(em, "mac_keychain") as keychain, patch.object(em, "request", return_value={"token": "fake"}):
            self.assertEqual(em.opensubtitles_session({})[1], "fake")
            keychain.assert_not_called()

    def test_invalid_cached_credentials_report_recovery(self):
        from unittest.mock import Mock
        backend = Mock()
        backend.get_password.return_value = json.dumps({"username": "test", "password": "old"})
        with patch.dict(os.environ, {}, clear=True), patch.object(em, "mac_keychain", return_value=backend), patch.object(em, "request", side_effect=em.APIHTTPError(401)) as req, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, "forget-login"):
                em.opensubtitles_session({})
            self.assertEqual(req.call_count, 1)
        backend.set_password.assert_not_called()

    def test_forget_only_matcher_record(self):
        from unittest.mock import Mock
        backend = Mock()
        backend.get_password.return_value = "saved"
        with patch.object(em, "mac_keychain", return_value=backend), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(["forget-login"]), 0)
        backend.delete_password.assert_called_once_with(em.KEYCHAIN_SERVICE, em.KEYCHAIN_ACCOUNT)

    def test_headless_missing_credentials_does_not_prompt(self):
        from unittest.mock import Mock
        backend = Mock()
        backend.get_password.return_value = None
        with patch.dict(os.environ, {}, clear=True), patch.object(em, "mac_keychain", return_value=backend), patch.object(sys.stdin, "isatty", return_value=False), patch("builtins.input") as prompt:
            with self.assertRaisesRegex(ValueError, "No saved"):
                em.opensubtitles_session({})
            prompt.assert_not_called()

    def test_opensubtitles_query_canonical_order_and_lowercase(self):
        query = em.opensubtitles_query({"parent_tmdb_id": 8592, "season_number": 1,
                                        "episode_number": 1, "languages": "EN",
                                        "order_by": "DOWNLOAD_COUNT"})
        self.assertEqual(query, "episode_number=1&languages=en&order_by=download_count&parent_tmdb_id=8592&season_number=1")

    def test_safe_redirect_retains_auth_on_same_endpoint(self):
        req = em.urllib.request.Request("https://api.opensubtitles.com/api/v1/subtitles?b=2&a=1",
                                       headers={"Api-Key": "test", "Authorization": "Bearer test"})
        redirect = em.SafeRedirect(True).redirect_request(
            req, None, 301, "Moved Permanently", {}, "https://api.opensubtitles.com/api/v1/subtitles?a=1&b=2")
        self.assertEqual(redirect.get_header("Authorization"), "Bearer test")
        self.assertEqual(redirect.get_header("Api-key"), "test")

    def test_safe_redirect_blocks_external_or_downgraded_authenticated_url(self):
        req = em.urllib.request.Request("https://api.opensubtitles.com/api/v1/subtitles",
                                       headers={"Authorization": "Bearer test"})
        for target in ("https://evil.example/api/v1/subtitles", "https://vip-api.opensubtitles.com/api/v1/subtitles",
                       "http://api.opensubtitles.com/api/v1/subtitles", "https://api.opensubtitles.com/api/v1/other",
                       "https://api.opensubtitles.com:444/api/v1/subtitles",
                       "https://someone@api.opensubtitles.com/api/v1/subtitles"):
            self.assertIsNone(em.SafeRedirect(True).redirect_request(req, None, 301, "", {}, target))

    def test_safe_redirect_does_not_repeat_post(self):
        req = em.urllib.request.Request("https://api.opensubtitles.com/api/v1/download", data=b"{}")
        self.assertIsNone(em.SafeRedirect(True).redirect_request(req, None, 307, "", {}, req.full_url))

    def test_uncredentialed_https_download_redirect(self):
        req = em.urllib.request.Request("https://download.example/sub")
        self.assertIsNotNone(em.SafeRedirect(False).redirect_request(req, None, 302, "", {}, "https://cdn.example/data"))
        self.assertIsNone(em.SafeRedirect(False).redirect_request(req, None, 302, "", {}, "http://cdn.example/data"))

    def test_automatic_stops_before_scan_if_no_refs(self):
        cache = self.setup_automatic()
        shutil.rmtree(cache / "tmdb-123" / "season-01" / "refs-en")
        (self.media / "title.mkv").write_bytes(b"fake")
        args = ["run", "--show-id", "123", "--season", "1", "--input", str(self.media), "--cache-dir", str(cache)]
        with patch.object(em, "cmd_fetch", side_effect=em.APIHTTPError(301)), patch.object(em, "cmd_scan") as scan, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(em.main(args), 1)
            scan.assert_not_called()
            self.assertIn("No usable reference subtitles", errors.getvalue())

    def test_auto_device_selection(self):
        with patch.object(sys, "platform", "darwin"), patch.object(em.platform, "machine", return_value="arm64"):
            self.assertEqual(em.choose_audio_device("auto"), "mps")
            self.assertEqual(em.choose_audio_device("cpu"), "cpu")
        with patch.object(sys, "platform", "darwin"), patch.object(em.platform, "machine", return_value="x86_64"):
            self.assertEqual(em.choose_audio_device("auto"), "cpu")
        with patch.object(sys, "platform", "linux"), patch.object(em.platform, "machine", return_value="aarch64"):
            self.assertEqual(em.choose_audio_device("auto"), "cpu")

    def test_mps_model_uses_float16_cpu_int8(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        factory = Mock()
        with patch.dict(sys.modules, {"faster_whisper": SimpleNamespace(WhisperModel=factory)}), contextlib.redirect_stdout(io.StringIO()):
            em.Audio("small", "mps")._make_model()
            factory.assert_called_with("small", device="mps", compute_type="float16")
            em.Audio("small", "cpu")._make_model()
            factory.assert_called_with("small", device="cpu", compute_type="int8")

    def test_mps_success_reuses_model(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        audio = em.Audio("small", "mps")
        model = Mock()
        model.transcribe.return_value = ([SimpleNamespace(text="matched")], None)
        with patch.object(audio, "_make_model", return_value=model) as loader:
            self.assertEqual(audio._transcribe_waveform("wave1", "en"), "matched")
            self.assertEqual(audio._transcribe_waveform("wave2", "en"), "matched")
            loader.assert_called_once()
        self.assertEqual(audio.device, "mps")

    def test_mps_loading_failure_falls_back_once(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        audio = em.Audio("small", "mps")
        cpu = Mock()
        cpu.transcribe.return_value = ([SimpleNamespace(text="cpu result")], None)
        requested = []
        def load():
            requested.append(audio.device)
            if audio.device == "mps":
                raise RuntimeError("Unsupported device")
            return cpu
        with patch.object(audio, "_make_model", side_effect=load), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(audio._transcribe_waveform("wave", "en"), "cpu result")
            self.assertEqual(audio._transcribe_waveform("wave2", "en"), "cpu result")
        self.assertEqual(requested, ["mps", "cpu"])
        self.assertEqual(audio.device, "cpu")

    def test_lazy_mps_failure_retries_entire_sample(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        audio = em.Audio("small", "mps")
        gpu = Mock()
        cpu = Mock()
        def fail_during_iteration():
            yield SimpleNamespace(text="partial GPU result")
            raise RuntimeError("Metal command failed")
        gpu.transcribe.return_value = (fail_during_iteration(), None)
        cpu.transcribe.return_value = ([SimpleNamespace(text="complete CPU result")], None)
        with patch.object(audio, "_make_model", side_effect=[gpu, cpu]) as loader, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(audio._transcribe_waveform("same waveform", "en"), "complete CPU result")
            self.assertEqual(audio._transcribe_waveform("next waveform", "en"), "complete CPU result")
            self.assertEqual(loader.call_count, 2)
        self.assertEqual(gpu.transcribe.call_args.args[0], "same waveform")
        self.assertEqual(cpu.transcribe.call_args_list[0].args[0], "same waveform")
        self.assertEqual(audio.device, "cpu")

    def test_cpu_failure_is_not_retried(self):
        audio = em.Audio("small", "cpu")
        with patch.object(audio, "_make_model", side_effect=RuntimeError("CPU failed")) as loader:
            with self.assertRaisesRegex(RuntimeError, "CPU failed"):
                audio._transcribe_waveform("wave", "en")
            loader.assert_called_once()

    def test_automatic_device_argument_forwarded(self):
        cache = self.setup_automatic()
        plan = self.make_plan(("high", "review", "unmatched"))
        def fake_scan(a):
            self.assertEqual(a.device, "cpu")
            em.json_write(a.plan, plan)
        args = ["run", "--show-id", "123", "--season", "1", "--input", str(self.media),
                "--cache-dir", str(cache), "--device", "cpu", "--dry-run"]
        with patch.object(em, "cmd_scan", side_effect=fake_scan) as scan, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(args), 0)
            scan.assert_called_once()

    def test_tokens(self):
        text = "1\n00:00:01,000 --> 00:00:02,000\n<i>Don't</i> [noise] stop!\n\n2\n00:00:02,000 --> 00:00:03,000\nKeep going."
        self.assertEqual(em.subtitle_tokens(text), ["dont", "stop", "keep", "going"])

    def test_identification_same_runtime(self):
        for n in [3, 1, 2]:
            result = self.ranked(n)
            self.assertEqual(result[0]["episode"], n)
            self.assertEqual(em.classify(result, True, 420)[0], "high")

    def test_incomplete_refs_never_high(self):
        self.assertEqual(em.classify(self.ranked(2), False, 420)[0], "review")

    def test_runtime_only_never_high(self):
        ranks = em.rank([], {}, {}, META, 420, "subtitle")
        self.assertEqual(em.classify(ranks, True, 420)[0], "unmatched")

    def test_unrelated_dialogue_never_high(self):
        refs, df = em.reference_index(self.refs, META)
        ranks = em.rank(em.subtitle_tokens(unique_text(928)), refs, df, META, 420, "subtitle")
        self.assertNotEqual(em.classify(ranks, True, 420)[0], "high")

    def test_audio_noisy_partial_dialogue(self):
        refs, df = em.reference_index(self.refs, META)
        original = unique_text(3).split()
        tokens = original[20:240]
        for i in range(0, len(tokens), 13):
            tokens[i] = "misheard"
        ranks = em.rank(tokens, refs, df, META, 420, "audio")
        self.assertEqual(ranks[0]["episode"], 3)
        self.assertEqual(em.classify(ranks, True, 420)[0], "high")

    def test_duplicate_downgrade(self):
        plan = self.make_plan(("high", "high", "unmatched"))
        plan["rows"][1]["candidates"] = plan["rows"][0]["candidates"]
        em.mark_duplicates(plan["rows"])
        self.assertEqual([r["status"] for r in plan["rows"]], ["review","review","unmatched"])

    def test_approval_is_per_row(self):
        plan = self.make_plan()
        self.assertEqual([r[0]["id"] for r in em.actions_for(plan, {})], [1])
        self.assertEqual([r[0]["id"] for r in em.actions_for(plan, {2: 2})], [1, 2])
        self.assertEqual([r[0]["id"] for r in em.actions_for(plan, {3: 3}, True)], [3])

    def test_duplicate_approval_rejected(self):
        plan = self.make_plan()
        with self.assertRaises(ValueError):
            em.actions_for(plan, {2: 1})

    def test_collision_rejected(self):
        plan = self.make_plan()
        row, n, p, dest = em.actions_for(plan, {})[0]
        dest.write_text("existing")
        with self.assertRaises(ValueError):
            em.actions_for(plan, {})
        self.assertEqual(dest.read_text(), "existing")
        self.assertTrue(p.exists())

    def test_changed_source_rejected(self):
        plan = self.make_plan()
        Path(plan["rows"][0]["source"]).write_text("changed")
        with self.assertRaises(ValueError):
            em.actions_for(plan, {})

    def test_symlink_rejected(self):
        plan = self.make_plan()
        source = Path(plan["rows"][0]["source"])
        original = source.with_suffix(".old")
        source.rename(original)
        source.symlink_to(original)
        with self.assertRaises(ValueError):
            em.actions_for(plan, {})

    def test_no_overwrite_at_move(self):
        plan = self.make_plan()
        row, n, p, dest = em.actions_for(plan, {})[0]
        dest.write_text("existing")
        with self.assertRaises(FileExistsError):
            em.safe_move(p, dest, row["fingerprint"])
        self.assertEqual(p.read_bytes(), b"fake-1")
        self.assertEqual(dest.read_text(), "existing")

    def test_apply_default_and_execute(self):
        plan = self.make_plan()
        plan_path = self.root / "plan.json"
        em.json_write(plan_path, plan)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(["apply", "--plan", str(plan_path)]), 0)
        self.assertTrue(all(Path(r["source"]).exists() for r in plan["rows"]))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(["apply", "--plan", str(plan_path), "--execute"]), 0)
        self.assertFalse(Path(plan["rows"][0]["source"]).exists())
        self.assertTrue(Path(plan["rows"][1]["source"]).exists())
        self.assertTrue(Path(plan["rows"][2]["source"]).exists())
        dest = self.media / "Synthetic Show (2026) - S01E01 - Episode 1.mkv"
        self.assertEqual(dest.read_bytes(), b"fake-1")
        journal = [json.loads(l) for l in Path(str(plan_path)+".journal.jsonl").read_text().splitlines()]
        self.assertEqual([r["state"] for r in journal], ["intent", "renamed"])

    def test_tmdb_metadata_mock(self):
        with patch.object(em, "tmdb", side_effect=[
            {"name": "Synthetic Show", "first_air_date": "2026-01-01"},
            {"episodes": [{"episode_number": 1, "name": "Pilot", "runtime": 40, "id": 22}]}
        ]):
            output = self.root / "metadata.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(em.main(["metadata", "--show-id", "123", "--season", "1", "--out", str(output)]), 0)
            self.assertEqual(em.json_read(output)["episodes"][0]["title"], "Pilot")

    def test_fetch_refs_verifies_episode(self):
        data = {"data": [
            {"attributes": {"language": "en", "feature_details": {"season_number": 1, "episode_number": 9,
                            "parent_tmdb_id": 123}, "files": [{"file_id": 900}]}},
            {"attributes": {"language": "en", "feature_details": {"season_number": 1, "episode_number": 1,
                            "parent_tmdb_id": 123}, "files": [{"file_id": 101}]}}
        ]}
        output = self.root / "fetched"
        subtitle = ("1\n00:00:01,000 --> 00:05:00,000\n" + unique_text(1)).encode()
        single = dict(META, episodes=META["episodes"][:1])
        meta = self.root / "single.json"
        em.json_write(meta, single)
        with patch.dict(os.environ, {"OPENSUBTITLES_API_KEY": "fake", "OPENSUBTITLES_TOKEN": "fake"}):
            with patch.object(em, "request", side_effect=[data, {"link": "https://example.invalid/ref", "remaining": 9}, subtitle]) as req:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(em.main(["fetch-refs","--metadata",str(meta),"--refs",str(output)]), 0)
                self.assertEqual(req.call_args_list[1].args[2]["file_id"], 101)
                url = req.call_args_list[0].args[0]
                items = em.urllib.parse.parse_qsl(em.urllib.parse.urlsplit(url).query)
                self.assertEqual(items, sorted(items))
                self.assertEqual(req.call_args_list[2].args[1], {"User-Agent": "EpisodeMatcher v" + em.VERSION})
                self.assertTrue(req.call_args_list[2].kwargs["raw"])
        self.assertTrue((output / "S01E01.101.srt").exists())

    def test_file_transfer_rejects_auth_headers(self):
        with patch.object(em.urllib.request, "build_opener") as opener:
            with self.assertRaisesRegex(ValueError, "must not include credentials"):
                em.request("https://example.invalid/sub", {"Authorization": "Bearer secret"}, raw=True)
            opener.assert_not_called()

    def test_file_transfer_public_user_agent_and_diagnostic(self):
        from unittest.mock import Mock
        opener = Mock()
        secret_url = "https://example.invalid/signed-value?private=secret"
        opener.open.side_effect = em.urllib.error.HTTPError(secret_url, 403, "Forbidden",
                            {"cf-ray": "abc123-DFW", "cf-mitigated": "challenge"}, None)
        with patch.object(em.urllib.request, "build_opener", return_value=opener) as build:
            with self.assertRaises(em.APIHTTPError) as exc:
                em.request(secret_url, {"User-Agent": "EpisodeMatcher v" + em.VERSION}, raw=True)
            self.assertIn("example.invalid", str(exc.exception))
            self.assertIn("abc123-DFW", str(exc.exception))
            self.assertIn("browser challenge", str(exc.exception))
            self.assertNotIn("signed-value", str(exc.exception))
            self.assertNotIn("private=secret", str(exc.exception))
            self.assertFalse(build.call_args.args[0].authenticated)
            self.assertEqual(opener.open.call_args.args[0].get_header("User-agent"), "EpisodeMatcher v" + em.VERSION)

    def test_fetch_stops_when_quota_exhausted(self):
        data = {"data": [{"attributes": {"language": "en", "feature_details": {
            "season_number": 1, "episode_number": 1, "parent_tmdb_id": 123},
            "files": [{"file_id": 101}]}}]}
        output = self.root / "quota"
        subtitle = ("1\n00:00:01,000 --> 00:05:00,000\n" + unique_text(1)).encode()
        with patch.dict(os.environ, {"OPENSUBTITLES_API_KEY": "fake", "OPENSUBTITLES_TOKEN": "fake"}):
            with patch.object(em, "request", side_effect=[data, {"link": "https://example.invalid/ref", "remaining": 0}, subtitle]) as req:
                with contextlib.redirect_stdout(io.StringIO()) as printed:
                    self.assertEqual(em.main(["fetch-refs", "--metadata", str(self.meta), "--refs", str(output)]), 0)
                self.assertIn("quota exhausted", printed.getvalue())
                self.assertEqual(req.call_count, 3)
        self.assertTrue((output / "S01E01.101.srt").exists())

    def test_output_folder(self):
        plan = self.make_plan()
        plan["output"] = str(self.root / "plex")
        row, n, source, dest = em.actions_for(plan, {})[0]
        self.assertEqual(dest.parent, self.root / "plex" / "Synthetic Show (2026)" / "Season 01")
        em.safe_move(source, dest, row["fingerprint"])
        self.assertTrue(dest.exists())
        self.assertFalse(source.exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_audio_extraction_mock_transcriber(self):
        from types import SimpleNamespace
        try:
            import numpy as np
        except ImportError:
            self.skipTest("NumPy not installed")
        p = self.media / "audio.mkv"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=16000", "-t", "60", "-c:a", "flac",
                        "-metadata:s:a:0", "language=eng", str(p)], check=True)
        duration, streams = em.probe(p)
        audio = em.Audio("small")
        calls = []
        def fake_transcribe(waveform, **kwargs):
            self.assertIsInstance(waveform, np.ndarray)
            self.assertEqual(waveform.dtype, np.float32)
            self.assertEqual(waveform.ndim, 1)
            self.assertEqual(waveform.shape[0], 15 * 16000)
            self.assertTrue(np.isfinite(waveform).all())
            self.assertGreater(np.max(np.abs(waveform)), 0.01)
            self.assertLessEqual(np.max(np.abs(waveform)), 1.0)
            self.assertEqual(kwargs["language"], "en")
            calls.append(waveform.shape)
            return [SimpleNamespace(text=unique_text(1))], None
        audio.model = SimpleNamespace(transcribe=fake_transcribe)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(audio.transcribe(p, streams, duration, "en", 30))
        self.assertEqual(len(calls), 3)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_actual_mkv_scan_and_rename(self):
        for idx, ep in enumerate([3, 1, 2]):
            src = self.media / f"title_t{idx:02d}.mkv"
            ref = self.refs / f"S01E{ep:02d}.srt"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "color=size=16x16:rate=1:duration=420", "-i", str(ref),
                            "-c:v", "ffv1", "-c:s", "srt", "-metadata:s:s:0", "language=eng",
                            str(src)], check=True)
        plan_path = self.root / "scan.json"
        with contextlib.redirect_stdout(io.StringIO()):
            code = em.main(["scan", "--input", str(self.media), "--metadata", str(self.meta),
                            "--refs", str(self.refs), "--plan", str(plan_path), "--audio", "off"])
        self.assertEqual(code, 0)
        plan = em.json_read(plan_path)
        self.assertEqual([r["candidates"][0]["episode"] for r in plan["rows"]], [3, 1, 2])
        self.assertEqual([r["status"] for r in plan["rows"]], ["high"]*3)
        self.assertEqual(len(list(self.media.glob("title*"))), 3)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(["apply", "--plan", str(plan_path), "--execute"]), 0)
        self.assertEqual(len(list(self.media.glob("title*"))), 0)
        self.assertEqual(len(list(self.media.glob("Synthetic Show*"))), 3)


if __name__ == "__main__":
    unittest.main()
