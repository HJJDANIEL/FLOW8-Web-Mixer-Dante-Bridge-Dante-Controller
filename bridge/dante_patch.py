"""One source per destination, numbered from 1. Zero disconnects the destination."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

FILE = Path.home() / ".config/flow8/dante.json"
SIZES = {"tx": 10, "out": 4}


def defaults():
    # Do not expose the main mix implicitly.
    return {"tx": [1,2,3,4,5,6,7,8,0,0], "out": [0,0,0,0]}


def validate(patch):
    if not isinstance(patch, dict) or patch.keys() != SIZES.keys():
        raise ValueError("需要完整的 TX 和 OUT 路由")
    for key, count in SIZES.items():
        channels = patch[key]
        if (not isinstance(channels, list) or len(channels) != count
                or any(type(i) is not int or not 0 <= i <= count for i in channels)):
            raise ValueError(f"{key.upper()} 需要 {count} 个 0–{count} 之间的整数")
    return patch


def load():
    try:
        return validate(json.loads(FILE.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return defaults()


def save(patch):
    validate(patch)
    FILE.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=FILE.parent, delete=False, encoding="utf-8") as f:
        tmp = Path(f.name)
        try:
            json.dump(patch, f)
            f.close()
            tmp.replace(FILE)
        finally:
            tmp.unlink(missing_ok=True)
