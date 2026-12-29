"""Repeat the Windows pairs on one logical CPU per performance core."""
import json
from pathlib import Path
import shutil

from affinity import K, check, cpus, initial, mask, me, selected
from repeat import collect

if __name__ == "__main__":
    dest = Path("windows-p")
    dest.mkdir()
    shutil.copyfile("windows/environment.json", dest / "environment.json")
    try:
        check(K.SetProcessAffinityMask(me, selected))
        assert mask() == selected
        topology = dict(cpus=cpus, initial=initial, selected=selected)
        (dest / "mask.json").write_text(json.dumps(topology) + "\n")
        collect(str(dest))
    finally:
        check(K.SetProcessAffinityMask(me, initial))
