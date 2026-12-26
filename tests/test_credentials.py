import unittest
from unittest.mock import Mock, patch

import episode_matcher_gui as gui


class CredentialTests(unittest.TestCase):
    def test_network_failure_is_not_keychain_error(self):
        backend = Mock()
        with patch.object(gui.engine, "request", side_effect=TimeoutError("sensitive")):
            with self.assertRaises(gui.LoginFailure) as caught:
                gui.verify_and_save_account(backend, "key", "name", "password")
        backend.set_password.assert_not_called()
        message = gui.settings_error(caught.exception)
        self.assertIn("OpenSubtitles", message)
        self.assertNotIn("sensitive", message)

    def test_status_shown_without_sensitive_values(self):
        msg = gui.settings_error(Exception(-25308, "sensitive"))
        self.assertIn("-25308", msg)
        self.assertNotIn("sensitive", msg)

    def test_failed_update_keeps_current_environment(self):
        env = {"TMDB_TOKEN": "existing"}
        backend = Mock()
        backend.set_password.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            gui.save_api_keys(backend, {"TMDB_TOKEN": "replacement"}, env)
        self.assertEqual(env, {"TMDB_TOKEN": "existing"})

    def test_check_removes_only_its_temporary_item_on_failure(self):
        backend = Mock()
        backend.get_password.return_value = "unexpected"
        with patch.object(gui, "native_keychain", return_value=backend):
            with self.assertRaises(RuntimeError):
                gui.keychain_check()
        service, account, _ = backend.set_password.call_args.args
        self.assertTrue(service.startswith("EpisodeMatcher.Check."))
        backend.delete_password.assert_called_once_with(service, account)
