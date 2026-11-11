"""Smoke-test the built GTSteam jar on a local, isolated Forge 1.12.2 server."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys

from build import CORE, STATE, TOOLS, get_source, gradle_home, java_home, local_settings
from remap_runtime import OUTPUT_HASH
from smoke_server import digest, prepare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-dir", type=Path,
                        help="isolated test server directory with an already accepted eula.txt")
    parser.add_argument("--current", action="store_true", help="test the main checkout's output")
    args = parser.parse_args()
    settings = local_settings()
    server_dir = args.server_dir or settings.get("server_dir")
    if not server_dir:
        parser.error("Supply --server-dir pointing to your isolated test server")
    java8 = java_home(settings, "java8", 8) / "bin" / ("java.exe" if os.name == "nt" else "java")
    steam = get_source(args.current) / "build" / "libs" / "gtsteam-1.9.0.jar"
    if not steam.is_file():
        parser.error(f"Build GTSteam first. Missing {steam}")
    forge_dir = STATE / "forge-server"
    mods = STATE / "server-dependencies"
    server = prepare(str(java8), forge_dir, mods)
    runtime = STATE / "runtime" / CORE
    if not runtime.is_file() or digest(runtime) != OUTPUT_HASH:
        subprocess.run([sys.executable, TOOLS / "remap_runtime.py", "--gradle-cache", gradle_home(settings),
                        "--java-home", java_home(settings, "java17", 17), "--forge", server,
                        "--mods", mods, "--input", STATE / "deps" / "libs" / CORE, "--output", runtime],
                       check=True)
    results = STATE / "checks" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    subprocess.run([sys.executable, TOOLS / "smoke_server.py", "--java", java8, "--forge-dir", forge_dir,
                    "--deps", mods, "--gregtech", runtime, "--gtsteam", steam, "--server-dir", server_dir,
                    "--results", results], check=True)


if __name__ == "__main__":
    main()
