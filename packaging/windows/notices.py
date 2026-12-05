"""Copy the redistribution notices of the packaged desktop runtime."""

from importlib.metadata import distribution
from pathlib import Path
from shutil import copyfile
import sys


def copy_notices(destination):
    for name in ("Pillow", "pypdfium2", "PyInstaller"):
        package = distribution(name)
        copies = []
        for entry in package.files or ():
            if "licenses" not in entry.parts and entry.name.lower() not in {"license", "license.txt", "copying.txt"}:
                continue
            relative = Path(entry.as_posix())
            if relative.is_absolute() or ".." in relative.parts:
                continue
            source = package.locate_file(entry)
            if source.is_file():
                target = destination / name / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(source, target)
                copies.append(target)
        if not copies:
            raise ValueError(f"Missing license files for {name}")

    base = Path(sys.base_prefix)
    copyfile(base / "LICENSE.txt", destination / "CPython-LICENSE.txt")
    for runtime in ("tcl8.6", "tk8.6"):
        source = base / "tcl" / runtime / "license.terms"
        if runtime == "tcl8.6" and not source.is_file():
            source = Path(__file__).with_name("Tcl-license.terms")
        if source.is_file():
            copyfile(source, destination / f"{runtime}-license.terms")


if __name__ == "__main__":
    copy_notices(Path(sys.argv[1]))
