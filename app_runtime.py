"""Paths and child-process entry points for both Python and a frozen Mac app."""
from __future__ import annotations
from pathlib import Path
import os
import sys
import shutil

FROZEN = bool(getattr(sys, "frozen", False))
SOURCE_DIR = Path(__file__).resolve().parent
SUPPORT_DIR = (Path.home() / "Library" / "Application Support" / "Episode Matcher"
               if FROZEN else SOURCE_DIR)
CACHE = SUPPORT_DIR / "work" / "automatic"

def engine_command(project=SOURCE_DIR, frozen=None, executable=None):
    """The installed bundle re-enters its own executable, not external Python."""
    frozen = FROZEN if frozen is None else frozen
    executable = executable or sys.executable
    if frozen:
        return [str(executable), "--engine-worker"]
    return [str(executable), "-u", str(Path(project) / "episode_matcher.py")]

def configure_runtime():
    """Never write into the signed app or depend on the former project/venv."""
    if FROZEN:
        resources = Path(sys._MEIPASS)
        media = resources / "media-tools"
        for tool in ("ffmpeg", "ffprobe"):
            binary = media / tool
            if not binary.is_file() or not os.access(binary, os.X_OK):
                raise RuntimeError(f"Bundled {tool} is missing. Reinstall Episode Matcher.")
        SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
        CACHE.mkdir(parents=True, exist_ok=True)
        os.environ["PATH"] = os.pathsep.join([str(media), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
        # Python's HTTPS stack needs a relocatable CA bundle. Keep an explicitly
        # provided enterprise CA path if it is set.
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    else:
        os.environ["PATH"] = os.pathsep.join([str(SOURCE_DIR / ".venv" / "bin"),
            "/opt/homebrew/bin", "/usr/local/bin", os.environ.get("PATH", "/usr/bin:/bin")])
    os.chdir(SUPPORT_DIR)

def worker_environment():
    env = os.environ.copy()
    if FROZEN:
        # Each worker is an independent process with a normally initialized
        # PyInstaller runtime. Its parent still controls its process group.
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env

def self_test():
    import subprocess
    import platform
    import numpy as np
    import av
    import ctranslate2
    import keyring.backends.macOS
    from faster_whisper import WhisperModel
    from faster_whisper.vad import get_vad_model
    import certifi
    assert Path(certifi.where()).is_file(), "CA bundle missing"
    assert np.zeros(3, dtype=np.float32).shape == (3,)
    # Load the actual bundled ONNX VAD model without downloading Whisper weights.
    get_vad_model()
    assert "int8" in ctranslate2.get_supported_compute_types("cpu"), "CPU int8 not supported"
    for s in ("ffmpeg", "ffprobe"):
        path = shutil.which(s)
        assert path, f"{s} missing"
        if FROZEN:
            assert Path(path).resolve() == (Path(sys._MEIPASS) / "media-tools" / s).resolve()
        subprocess.run([path, "-version"], check=True, stdout=subprocess.DEVNULL)
    print(f"Standalone dependencies verified ({platform.machine()}).", flush=True)
