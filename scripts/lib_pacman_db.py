"""Download and parse pacman sync databases (*.db)."""

import io
import shutil
import subprocess
import tarfile
import time
import urllib.request

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def fetch(url, retries=3, timeout=60):
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "patched-drivers-ci"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(5 * attempt)
    raise RuntimeError(f"error=download url={url} cause={last}")


def _decompress(data):
    if data[:4] != ZSTD_MAGIC:
        return data  # tarfile handles gzip/xz/plain itself
    try:
        from compression import zstd  # Python 3.14+

        return zstd.decompress(data)
    except ImportError:
        if not shutil.which("zstd"):
            raise RuntimeError("error=no_zstd")
        return subprocess.run(["zstd", "-dcq"], input=data, capture_output=True, check=True).stdout


def parse_desc(text):
    fields, key = {}, None
    for line in text.splitlines():
        if line.startswith("%") and line.endswith("%") and len(line) > 2:
            key = line[1:-1]
            fields[key] = []
        elif line and key:
            fields[key].append(line)
    return fields


def parse_db(data):
    """Return {pkgname: desc_fields} for a raw .db file."""
    pkgs = {}
    with tarfile.open(fileobj=io.BytesIO(_decompress(data)), mode="r:*") as tar:
        for member in tar:
            if not member.isfile() or not member.name.endswith("/desc"):
                continue
            fields = parse_desc(tar.extractfile(member).read().decode("utf-8", "replace"))
            name = fields.get("NAME", [None])[0]
            if name:
                pkgs[name] = fields
    return pkgs


def load_db(url):
    return parse_db(fetch(url))


def first(fields, key):
    vals = fields.get(key) or [None]
    return vals[0]
