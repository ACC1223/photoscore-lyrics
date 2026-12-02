from pathlib import Path
from tempfile import NamedTemporaryFile


def write_bytes(destination: Path, content: bytes) -> None:
    with NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(content)
            output.close()
            temporary.replace(destination)
        finally:
            output.close()
            temporary.unlink(missing_ok=True)
