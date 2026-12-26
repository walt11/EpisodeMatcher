import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import app_runtime

class RuntimeTests(unittest.TestCase):
    def test_frozen_command_uses_bundled_executable(self):
        executable = "/Applications/Episode Matcher.app/Contents/MacOS/Episode Matcher"
        self.assertEqual(app_runtime.engine_command(Path("/old/python/project"), True, executable),
                         [executable, "--engine-worker"])

    def test_source_command_keeps_original_cli(self):
        self.assertEqual(app_runtime.engine_command(Path("/tmp/project"), False, "/python"),
                         ["/python", "-u", "/tmp/project/episode_matcher.py"])

    def test_worker_reentry_isolated_from_parent(self):
        with patch.object(app_runtime, "FROZEN", True):
            self.assertEqual(app_runtime.worker_environment()["PYINSTALLER_RESET_ENVIRONMENT"], "1")

    def test_worker_dispatch_without_gui_or_terminal_prompt(self):
        root=Path(__file__).resolve().parents[1]
        result=subprocess.run([sys.executable,str(root/"episode_matcher_gui.py"),"--engine-worker","--version"],
                              capture_output=True,text=True,timeout=10,cwd=root)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),"1.3.0")

if __name__=="__main__":
    unittest.main()
