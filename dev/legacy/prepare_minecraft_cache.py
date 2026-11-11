"""Preseed the Minecraft 1.12.2 inputs for RetroFuturaGradle 1.4.1 in a dedicated Gradle home."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from prepare_dependencies import download, fetch_verified


def read_index(path, manifest_url):
    try:
        entries = json.loads(path.read_bytes())["versions"]
        return any(item.get("id") == "1.12.2" and item.get("url") == manifest_url for item in entries)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def prepare_index(dest, cached, manifest_url):
    # RFG reads the global launcher index during project configuration.
    # Keep Mojang's complete index, which changes as new versions appear.
    if read_index(dest, manifest_url):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(dir=dest.parent, prefix=".version-index-")
    os.close(fd)
    temp = Path(filename)
    try:
        if cached and read_index(cached, manifest_url):
            shutil.copyfile(cached, temp)
        else:
            download("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json", temp)
        if not read_index(temp, manifest_url):
            raise RuntimeError("Mojang index does not list the pinned Minecraft 1.12.2 manifest")
        os.replace(temp, dest)
    finally:
        temp.unlink(missing_ok=True)


def extract(archive, dest):
    dest.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive) as source:
        # Only checksum-verified publisher archives reach this point.
        for member in source.infolist():
            result = (dest / member.filename).resolve()
            if not result.is_relative_to(dest.resolve()):
                raise ValueError("Archive entry escapes its output directory: %s" % member.filename)
        source.extractall(dest)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--gradle-home", type=Path, required=True)
    args.add_argument("--from-gradle-home", type=Path, help="optional source of cached Mojang inputs")
    args.add_argument("--from-archives", type=Path, help="optional source of the original MCP/Forge archives")
    args = args.parse_args()
    entries = json.loads(Path(__file__).with_name("mcp.lock.json").read_text(encoding="utf-8"))
    vanilla = Path("caches/retro_futura_gradle/mc-vanilla")
    downloads = args.gradle_home / "caches/gtsteam-legacy-downloads"
    source_vanilla = args.from_gradle_home / vanilla if args.from_gradle_home else None
    index = "all_versions_manifest.json"
    prepare_index(args.gradle_home / vanilla / index, source_vanilla / index if source_vanilla else None, entries[0]["urls"][0])
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = []
        for item in entries:
            if "vanilla" in item:
                dest = args.gradle_home / vanilla / item["vanilla"]
                cached = source_vanilla / item["vanilla"] if source_vanilla else None
            else:
                dest = downloads / item["name"]
                cached = args.from_archives / item["name"] if args.from_archives else None
            futures.append(pool.submit(fetch_verified, item, dest, cached))
        for future in futures:
            future.result()
    for item in entries:
        if "unpack" in item:
            dest = args.gradle_home / "caches/minecraft" / item["unpack"]
            extract(downloads / item["name"], dest)
            if item["name"].endswith("-userdev.jar"):
                extract(dest / "sources.zip", dest / "src/main/java")
                extract(dest / "resources.zip", dest / "src/main/resources")
    print("Verified and prepared Minecraft 1.12.2, Forge 2847 userdev and stable_39 mappings in %s" % args.gradle_home.resolve())


if __name__ == "__main__":
    main()
