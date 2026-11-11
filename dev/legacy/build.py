"""Build the unmodified 1.12.2 source with the upstream Gradle wrapper."""
import argparse
import filecmp
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent.parent
STATE = ROOT / ".legacy-dev"
BASELINE = "2ce5e1e8b9423ea33a0d71f1c123e909053b0e0e"
CORE = "gregtech-gtqt-1.12.2-1.9.0.jar"


def local_settings():
    config = STATE / "settings.json"
    return json.loads(config.read_text(encoding="utf-8-sig")) if config.exists() else {}


def gradle_home(settings):
    location = os.environ.get("GTSTEAM_GRADLE_CACHE") or settings.get("gradle_cache") or STATE / "gradle"
    return Path(location).resolve()


def java_home(settings, key, major):
    value = os.environ.get("GTSTEAM_" + key.upper()) or settings.get(key) or STATE / "jdks" / key
    home = Path(value).resolve()
    release = home / "release"
    expected = "1.8." if major == 8 else f"{major}."
    if not release.is_file() or f'JAVA_VERSION="{expected}' not in release.read_text():
        sys.exit(f"Set GTSTEAM_{key.upper()} to JDK {major}, or install it at {home}")
    return home


def get_source(current):
    if current:
        return ROOT
    source = STATE / "baseline"
    if not source.exists():
        subprocess.run(["git", "worktree", "add", "--detach", source, BASELINE], cwd=ROOT, check=True)
    if not (source / ".git").is_file():
        sys.exit(f"Expected a Git worktree at {source}")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if head != BASELINE:
        sys.exit(f"Expected the baseline at {source} to be {BASELINE}; found {head}")
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", action="store_true", help="use the main checkout including your changes")
    parser.add_argument("--offline", action="store_true", help="use a previously populated Gradle cache")
    parser.add_argument("tasks", nargs="*", default=["build"], help="Gradle tasks; defaults to build")
    args = parser.parse_args()
    STATE.mkdir(exist_ok=True)
    settings = local_settings()
    java8, java16, java17 = [java_home(settings, "java" + str(n), n) for n in (8, 16, 17)]
    env = {**os.environ, "JAVA_HOME": str(java17), "GRADLE_USER_HOME": str(gradle_home(settings))}
    deps = STATE / "deps"
    subprocess.run([sys.executable, TOOLS / "prepare_dependencies.py", "--output", deps], check=True)
    source = get_source(args.current)
    core = source / "libs" / CORE
    core.parent.mkdir(exist_ok=True)
    if not core.exists():
        shutil.copyfile(deps / "libs" / CORE, core)
    elif not filecmp.cmp(core, deps / "libs" / CORE, shallow=False):
        sys.exit(f"A different GregTech dependency already exists at {core}")
    wrapper = source / ("gradlew.bat" if os.name == "nt" else "gradlew")
    # This RFG 1.4.1 download targets MC <=1.8. 1.12.2 uses bundled ForgeFlower.
    if not args.offline:
        subprocess.run([sys.executable, "-B", TOOLS / "prepare_minecraft_cache.py",
                        "--gradle-home", env["GRADLE_USER_HOME"]], check=True)
    command = [wrapper, "--no-daemon", "--console=plain", "-I", TOOLS / "repositories.gradle",
               f"-Dgtsteam.dev.maven={deps / 'maven'}",
               f"-Porg.gradle.java.installations.paths={java8},{java16}",
               "-Porg.gradle.java.installations.auto-download=false", "--max-workers=4",
               "-x", "downloadFernflower"]
    if args.offline:
        command.append("--offline")
    return subprocess.run(command + args.tasks, cwd=source, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
