"""Preserve installed package copyright/license text alongside the app."""
import importlib.metadata as metadata
from pathlib import Path
import re
import shutil
import sys
target=Path(sys.argv[1])
target.mkdir(parents=True,exist_ok=True)
for dist in metadata.distributions():
    name=re.sub(r"[^a-zA-Z0-9._-]","_",dist.metadata.get("Name","unknown"))
    folder=target/f"{name}-{dist.version}"
    for entry in dist.files or ():
        base=entry.name.lower()
        if not (base.startswith(("license","licence","copying","copyright","notice")) or "licenses" in entry.parts):
            continue
        src=Path(dist.locate_file(entry))
        if src.is_file():
            folder.mkdir(exist_ok=True)
            # A path-qualified name prevents files with duplicate basenames.
            dest=folder/("_".join(entry.parts).replace("..","_"))
            shutil.copyfile(src,dest)
