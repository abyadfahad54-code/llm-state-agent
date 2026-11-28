import json
from pathlib import Path


def reserve_output_file(output_path):
    """Create a new batch path exclusively, refusing to replace prior results."""
    path = Path(output_path)
    try:
        with path.open("x", encoding="utf-8"):
            pass
    except FileExistsError as error:
        raise FileExistsError(f"Refusing to overwrite existing batch file: {path}") from error
    return path


def append_result(output_path, result):
    """Append one structured experiment record without altering prior runs."""
    with Path(output_path).open("a", encoding="utf-8") as output_file:
        output_file.write(json.dumps(result, sort_keys=True) + "\n")
