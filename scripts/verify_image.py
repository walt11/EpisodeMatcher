"""Release an unmounted build image left open by hdiutil before verification."""
from pathlib import Path
import plistlib
import subprocess
import sys

image = Path(sys.argv[1]).resolve()
info = plistlib.loads(subprocess.check_output(["hdiutil", "info", "-plist"]))
for entry in info["images"]:
    if entry.get("image-path") != str(image):
        continue
    entities = entry.get("system-entities", [])
    if any(device.get("mount-point") for device in entities):
        raise SystemExit(f"Eject {image.name} before verifying it.")
    if entities:
        subprocess.run(["hdiutil", "detach", entities[0]["dev-entry"]], check=True)
subprocess.run(["hdiutil", "verify", image], check=True)
