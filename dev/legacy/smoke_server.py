"""Boot the pinned Forge server, save a new world, check FML's saved mod set, stop."""

import argparse
from contextlib import contextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile


FORGE = "forge-1.12.2-14.23.5.2860"
FORGE_SHA = "cd3fbf85d7ca744507fd6a37a41b90122d43e616a4f8962332b1b658655e8a64"
SERVER_SHA = "fe1f9274e6dad9191bf6e6e8e36ee6ebc737f373603df0946aafcded0d53167e"
INSTALLER_SHA = "ea7c33ba95e3993a98d0e9e38168c0759ec323a18675a71d938e1f3f70e6e8e7"
DEPENDENCIES = {
    "!configanytime-3.0.jar": (
        "https://mediafilez.forgecdn.net/files/5212/709/%21configanytime-3.0.jar",
        "29fe190f0d1bb0b3841b2b9f315a5d561cab9f587df6164a0205440540577575"),
    "!mixinbooter-10.6.jar": (
        "https://mediafilez.forgecdn.net/files/6344/449/%21mixinbooter-10.6.jar",
        "c74998ccd73e6722b2b1f0d236c7b9c0b34572a892a3810d5e49557d96a356bd"),
    "CodeChickenLib-1.12.2-3.2.3.358-universal.jar": (
        "https://mediafilez.forgecdn.net/files/2779/848/CodeChickenLib-1.12.2-3.2.3.358-universal.jar",
        "5f8499f7ee2590e45110bbf296b2bf101aec15897e28d5e9759cf8f2387d8a74"),
    "modularui-3.1.5.jar": (
        "https://github.com/CleanroomMC/ModularUI/releases/download/v3.1.5/modularui-3.1.5.jar",
        "faed2f57c620b180f7730ea4767a7bfde7a54a94997626577ed53cd264616ce4"),
    "theoneprobe-1.12-1.4.28.jar": (
        "https://mediafilez.forgecdn.net/files/2667/280/theoneprobe-1.12-1.4.28.jar",
        "f3e5048dbe58f37f98f8130886ede880ac5b3333ee73cae2381c337e500c4bd1"),
}
TEST_LOCK = ".gtsteam-test.lock"
BACKUP = ".steamtech-smoke-originals"
WORLD = "steamtech-smoke"


def digest(path, algorithm="sha256"):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def fetch(path, url, expected, algorithm="sha256"):
    if path.is_file() and digest(path, algorithm) == expected:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as destination:
        temp = Path(destination.name)
    try:
        request = Request(url, headers={"User-Agent": "GTSteam-legacy-dev/1.0"})
        with urlopen(request, timeout=60) as source, temp.open("wb") as destination:
            shutil.copyfileobj(source, destination)
        if digest(temp, algorithm) != expected:
            raise ValueError(f"{algorithm} mismatch for {url}")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def prepare(java, forge_dir, deps):
    version = subprocess.check_output([java, "-version"], stderr=subprocess.STDOUT, text=True)
    if not re.search(r'version "1\.8\.', version):
        raise ValueError("--java must point to Java 8")
    forge_dir.mkdir(parents=True, exist_ok=True)
    server = forge_dir / (FORGE + ".jar")
    minecraft = forge_dir / "minecraft_server.1.12.2.jar"
    installer = forge_dir / (FORGE + "-installer.jar")
    url = "https://maven.minecraftforge.net/net/minecraftforge/forge/1.12.2-14.23.5.2860/"
    fetch(installer, url + installer.name, INSTALLER_SHA)
    # This Forge installer has no server processors. Stage its exact universal JAR and launch
    # libraries with Python's TLS stack: legacy Java 8 can fail to negotiate the current CDN.
    with ZipFile(installer) as archive:
        if not server.is_file() or digest(server) != FORGE_SHA:
            embedded = "maven/net/minecraftforge/forge/1.12.2-14.23.5.2860/" + server.name
            data = archive.read(embedded)
            if hashlib.sha256(data).hexdigest() != FORGE_SHA:
                raise ValueError("Unexpected Forge universal JAR")
            server.write_bytes(data)
        for entry in json.loads(archive.read("version.json"))["libraries"]:
            artifact = entry["downloads"]["artifact"]
            if artifact["url"]:
                fetch(forge_dir / "libraries" / artifact["path"], artifact["url"], artifact["sha1"], "sha1")
    fetch(minecraft, "https://piston-data.mojang.com/v1/objects/886945bfb2b978778c3a0288fd7fab09d315b25f/server.jar",
          SERVER_SHA)
    for name, (url, checksum) in DEPENDENCIES.items():
        fetch(deps / name, url, checksum)
    return server


@contextmanager
def server_lock(directory):
    # Use the existing loopback rig's locking protocol on Windows. Leave the reusable lock file.
    with (directory / TEST_LOCK).open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


@contextmanager
def staged_directory(directory, results):
    # Never copy, create, replace or edit an EULA file, even temporarily.
    consent = directory / "eula.txt"
    if (not consent.is_file() or consent.is_symlink()
            or "eula=true" not in consent.read_text(encoding="utf-8-sig").splitlines()):
        raise ValueError("Choose an isolated server directory whose eula.txt you have already accepted")
    with server_lock(directory):
        keep = {TEST_LOCK, "eula.txt"}
        originals = {p.name for p in directory.iterdir()} - keep
        if BACKUP in originals:
            raise RuntimeError(f"Interrupted run: keep all files and recover originals from {directory / BACKUP}")
        if originals:
            props = directory / "server.properties"
            whitelist = directory / "whitelist.json"
            if (directory.name != "dedicatedLoopbackServer" or not props.is_file() or not whitelist.is_file()
                    or "server-ip=127.0.0.1" not in props.read_text().splitlines()
                    or "SQDedicatedTest" not in whitelist.read_text()):
                raise ValueError("Use an isolated empty directory containing only an accepted eula.txt")
            port_match = re.search(r"(?m)^server-port=(\d+)$", props.read_text())
            with socket.socket() as port_check:
                port_check.bind(("127.0.0.1", int(port_match[1]) if port_match else 25565))
            keep.add("loopback-test-world")
            originals.discard("loopback-test-world")
        backup = directory / BACKUP
        archive = results / "server-files"
        archive.mkdir()
        backup.mkdir()
        try:
            for name in sorted(originals):
                (directory / name).rename(backup / name)
            yield
        finally:
            # Original files never leave the volume. Archive only the files from this smoke run.
            for item in directory.iterdir():
                if item.name in keep or item == backup:
                    continue
                if item.name not in originals or (backup / item.name).exists():
                    shutil.move(str(item), str(archive / item.name))
            for item in backup.iterdir():
                item.rename(directory / item.name)
            backup.rmdir()


def boot(java, server, directory, results, timeout):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (directory / "server.properties").write_text(
        f"server-ip=127.0.0.1\nserver-port={port}\nlevel-name={WORLD}\n"
        "online-mode=true\nwhite-list=true\nmax-players=1\nenable-rcon=false\nenable-query=false\n"
        "allow-nether=false\nview-distance=3\nspawn-protection=0\nlevel-type=FLAT\ngenerate-structures=false\n",
        encoding="ascii")
    (directory / "whitelist.json").write_text("[]", encoding="ascii")
    args = [java, "-Xms512m", "-Xmx3g", "-Dfile.encoding=UTF-8", "-jar", str(server), "nogui",
            "--universe", str(results / "worlds"), "--world", WORLD]
    with (results / "console.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(args, cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        lines = queue.Queue()

        def read_console():
            try:
                for line in proc.stdout:
                    log.write(line)
                    log.flush()
                    lines.put(line)
            finally:
                lines.put(None)

        reader = threading.Thread(target=read_console, daemon=True)
        reader.start()
        ready = False
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    line = lines.get(timeout=0.5)
                except queue.Empty:
                    continue
                if line is None:
                    break
                if "Done (" in line and "For help" in line:
                    ready = True
                    proc.stdin.write("save-all flush\nstop\n")
                    proc.stdin.flush()
                    break
            if not ready:
                raise RuntimeError(f"Forge did not reach server ready; see {log.name}")
            if proc.wait(timeout=60):
                raise RuntimeError(f"Forge failed during shutdown; see {log.name}")
        finally:
            if proc.poll() is None:
                try:
                    proc.stdin.write("stop\n")
                    proc.stdin.flush()
                    proc.wait(timeout=20)
                except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
                    proc.kill()
                    proc.wait()
            reader.join()
            proc.stdin.close()
            proc.stdout.close()
    data = gzip.decompress((results / "worlds" / WORLD / "level.dat").read_bytes())
    _, found, modlist = data.partition(b"\x09\x00\x07ModList\x0a")
    if not found or any(b"\x08\x00\x05ModId" + len(mod).to_bytes(2, "big") + mod not in modlist
                        for mod in (b"gregtech", b"gtsteam")):
        raise ValueError("Fresh level.dat does not record both gregtech and gtsteam in FML ModList")
    console = (results / "console.log").read_text(encoding="utf-8")
    if "Forge Mod Loader has successfully loaded" not in console or "Unloading dimension 0" not in console:
        raise ValueError("Forge did not report successful mod loading and overworld shutdown")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("java", "forge-dir", "deps", "gregtech", "gtsteam", "server-dir", "results"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    java = str(args.java.resolve(strict=True))
    directory = args.server_dir.resolve(strict=True)
    results = args.results.resolve()
    deps = args.deps.resolve()
    forge_dir = args.forge_dir.resolve()
    files = [args.gregtech.resolve(strict=True), args.gtsteam.resolve(strict=True)]
    for source in [deps, forge_dir, *files, results]:
        if directory == source or directory in source.parents or source in directory.parents:
            raise ValueError("Keep Forge, input JARs, dependencies and results separate from --server-dir")
    server = prepare(java, forge_dir, deps)
    files.extend(deps / name for name in DEPENDENCIES)
    results.mkdir(parents=True)
    with staged_directory(directory, results):
        mods = directory / "mods"
        mods.mkdir()
        for path in files:
            target = mods / path.name
            if target.exists():
                raise ValueError(f"Colliding mod filenames: {target.name}")
            shutil.copyfile(path, target)
        boot(java, server, directory, results, args.timeout)
    record = {"forge": FORGE, "world": WORLD, "modIdsVerified": ["gregtech", "gtsteam"],
              "sha256": {p.name: digest(p) for p in [server, *files]}}
    (results / "verified.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"PASS: {results / 'verified.json'}")


if __name__ == "__main__":
    main()
