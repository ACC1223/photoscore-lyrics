"""Open the PhotoScore lyric editor."""

import argparse
import os
from pathlib import Path
import sys

from .ocr_client import service_url
from .ocr_protocol import DEFAULT_OCR_URL


def profile_cache():
    appdata = os.environ.get("APPDATA")
    if appdata:
        path = Path(appdata) / "Neuratron" / "MusicPages_v5"
        if (path / "!Index").is_file():
            return path
    return None


def _configure_windows_tk():
    if os.name == "nt" and sys.prefix != sys.base_prefix:
        # Some Windows venv launchers miss the base Python installation's tcl directory.
        tcl = Path(sys.base_prefix) / "tcl"
        for variable, directory, filename in (("TCL_LIBRARY", "tcl8.6", "init.tcl"),
                                               ("TK_LIBRARY", "tk8.6", "tk.tcl")):
            library = tcl / directory
            if (library / filename).is_file():
                os.environ.setdefault(variable, str(library))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?", help="PhotoScore .opt or saved .lyrics.json")
    parser.add_argument("--cache", type=Path, help="PhotoScore MusicPages_v5 directory")
    parser.add_argument("--ocr-url", default=os.environ.get("LYRIC_OCR_URL", DEFAULT_OCR_URL),
                        help="Base address of the OCR service")
    parser.add_argument("--write-sibelius-plugin", type=Path, metavar="FILE",
                        help="Write the companion ManuScript plugin to a new .plg file and exit")
    options = parser.parse_args(argv)
    if options.write_sibelius_plugin:
        from .sibelius_lyrics import plugin_data

        if options.write_sibelius_plugin.suffix.lower() != ".plg":
            parser.error("the plugin path must end in .plg")
        try:
            with options.write_sibelius_plugin.open("xb") as stream:
                stream.write(plugin_data())
        except OSError as error:
            parser.exit(1, f"Could not write the Sibelius plugin: {error}\n")
        return 0
    try:
        address = service_url(options.ocr_url)
    except ValueError as error:
        parser.error(str(error))

    _configure_windows_tk()
    from .lyric_editor import show

    show(options.cache or profile_cache(), options.file, ocr_url=address,
         ocr_token=os.environ.get("LYRIC_OCR_TOKEN"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
