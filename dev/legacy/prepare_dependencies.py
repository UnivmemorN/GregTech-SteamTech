"""Materialize the pinned supplemental Maven repository and upstream GregTech compile jar.

Run with Python 3.9+; output binaries are local build inputs, not deliverables.
All external bytes, including an optional local cache, must match the lock file.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from urllib.request import Request, urlopen


def matches(path, entry):
    if not path.is_file() or path.stat().st_size != entry["size"]:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == entry["sha256"]


def download(url, dest):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; GTSteam-legacy-dev)", "Accept-Encoding": "identity"})
    with urlopen(request, timeout=60) as response, dest.open("wb") as out:
        if response.status != 200:
            raise OSError("expected a complete HTTP 200 response; got %d" % response.status)
        shutil.copyfileobj(response, out)


def fetch_verified(entry, dest, cached=None):
    if matches(dest, entry):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    handle, filename = tempfile.mkstemp(prefix="." + dest.name + "-", dir=dest.parent)
    os.close(handle)
    temp = Path(filename)
    try:
        if cached and matches(cached, entry):
            shutil.copyfile(cached, temp)
        elif "text" in entry:
            # Historical Forge requests four Scala jars under the old group and
            # the RFG release publishes a shaded plugin jar without its marker.
            # These small Maven descriptors are declared directly in the lock.
            temp.write_bytes(entry["text"].encode("utf-8"))
        else:
            errors = []
            urls = entry["urls"]
            for attempt, url in enumerate(urls * 3):
                if attempt and attempt % len(urls) == 0:
                    time.sleep(1)
                try:
                    download(url, temp)
                    if not matches(temp, entry):
                        raise OSError("download did not match the pinned size or SHA-256")
                    break
                except (OSError, HTTPException) as exc:
                    errors.append("%s: %s" % (url, exc))
            else:
                raise RuntimeError("Unable to obtain %s\n%s" % (dest, "\n".join(errors)))
        if not matches(temp, entry):
            raise ValueError("Invalid staged bytes for %s" % dest)
        os.replace(temp, dest)
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--from-maven-cache", type=Path, help="optional verified Maven-layout seed")
    parser.add_argument("--from-core", type=Path, help="optional pinned author GregTech compile jar")
    args = parser.parse_args()
    entries = json.loads(Path(__file__).with_name("dependencies.lock.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = []
        for entry in entries:
            relative = Path(entry["path"])
            cached = args.from_core
            if relative.parts[0] == "maven":
                cached = args.from_maven_cache.joinpath(*relative.parts[1:]) if args.from_maven_cache else None
            futures.append(pool.submit(fetch_verified, entry, args.output / relative, cached))
        for future in futures:
            future.result()
    print("Verified %d dependency files in %s" % (len(entries), args.output.resolve()))


if __name__ == "__main__":
    main()
