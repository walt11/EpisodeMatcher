"""Reject native binaries requiring a build machine's absolute library paths."""
from pathlib import Path
import subprocess
import sys

root=Path(sys.argv[1]).resolve()
magics={bytes.fromhex(s) for s in (
    "feedface","cefaedfe","feedfacf","cffaedfe","cafebabe","bebafeca","cafebabf","bfbafeca")}
checked=0
for f in root.rglob("*"):
    if f.is_symlink() or not f.is_file():
        continue
    with f.open("rb") as stream:
        if stream.read(4) not in magics:
            continue
    # Some non-Mach-O formats also start with CAFEBABE (Java classes).
    kind=subprocess.run(["/usr/bin/file","-b",str(f)],text=True,capture_output=True,check=True).stdout
    if "Mach-O" not in kind:
        continue
    if "arm64" not in kind:
        raise RuntimeError(f"No ARM64 slice: {f.relative_to(root)}: {kind}")
    output=subprocess.run(["/usr/bin/otool","-L",str(f)],text=True,capture_output=True,check=True).stdout
    if f == root/"Contents/MacOS/Episode Matcher" and "/AVKit.framework/" not in output:
        raise RuntimeError("Missing AVKit dependency for native video playback")
    id_result=subprocess.run(["/usr/bin/otool","-D",str(f)],text=True,capture_output=True)
    ids={line.strip() for line in id_result.stdout.splitlines()[1:]
         if line.strip() and not line.endswith(":")}
    for line in output.splitlines():
        if not line.startswith(("\t"," ")):
            continue
        dependency=line.strip().split(" (compatibility version",1)[0]
        if dependency in ids:
            continue
        if not dependency.startswith(("/usr/lib/","/System/Library/","@rpath/","@loader_path/","@executable_path/")):
            raise RuntimeError(f"Non-relocatable dependency in {f.relative_to(root)}: {dependency}")
    checked+=1
assert checked>5, "Did not inspect the expected native binaries"
print(f"Audited {checked} ARM64-compatible Mach-O files; no absolute non-system dependencies.")
