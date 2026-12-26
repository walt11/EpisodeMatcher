"""Sign nested native code first, then enclosing frameworks and application."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

app = Path(sys.argv[1])
identity = sys.argv[2]


def sign(path):
    subprocess.run(["/usr/bin/codesign", "--force", "--timestamp", "--options", "runtime",
                    "--sign", identity, str(path)], check=True, stdout=subprocess.DEVNULL)


frameworks = app / "Contents" / "Frameworks"
binaries = []
for path in frameworks.rglob("*"):
    if path.is_symlink() or not path.is_file():
        continue
    with path.open("rb") as stream:
        if stream.read(4).hex() in {"cffaedfe", "feedfacf", "cafebabe", "cafebabf"}:
            binaries.append(path)
with ThreadPoolExecutor(max_workers=4) as pool:
    list(pool.map(sign, binaries))
containers = (f for f in frameworks.rglob("*") if f.suffix in {".framework", ".app", ".xpc"} and f.is_dir())
for folder in sorted(containers, key=lambda p: -len(p.parts)):
    if not folder.is_symlink():
        sign(folder)
sign(app / "Contents/MacOS/EpisodeWorker")
sign(app)
