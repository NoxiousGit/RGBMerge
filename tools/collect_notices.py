from pathlib import Path
from importlib.metadata import distribution
import shutil
import sys

def collect(destination):
    prefix = Path(sys.base_prefix)
    shutil.copyfile(prefix / "LICENSE.txt", destination / "CPython-3.13.16-LICENSE.txt")
    for notice in (prefix / "tcl").rglob("license.terms"):
        shutil.copyfile(notice, destination / (notice.parent.name + "-license.terms"))
    for package in ("openrgb-python", "pillow", "pyinstaller", "six"):
        wheel = distribution(package)
        for entry in wheel.files:
            if ".dist-info/" not in str(entry) or "license" not in str(entry).lower():
                continue
            relative = str(entry).split(".dist-info/", 1)[1]
            target = destination / "wheel-notices" / package.replace("-", "_") / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(wheel.locate_file(entry), target)

if __name__ == "__main__":
    collect(Path(sys.argv[1]))
