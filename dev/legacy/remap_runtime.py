"""Produce the production-name GregTech dependency from its pinned public development jar."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


# Pinned MCP stable_39 tables and Mojang 1.12.2 vanilla client, generated/fetched by RFG.
MAPPING_INPUTS = {
    "minecraft/de/oceanlabs/mcp/mcp_stable/39/rfg_srgs/notch-srg.srg":
        "ca7b12a50e7eea671c129b45a3d430d9873c4ee4b9eb3fcdee52ef48e382b38c",
    "minecraft/de/oceanlabs/mcp/mcp_stable/39/rfg_srgs/mcp-srg.srg":
        "3ecd63cdacfde709d061203c63d4fbe4eb07df488babb6e9bbc91cd9f000bfca",
    "retro_futura_gradle/mc-vanilla/1.12.2/client.jar":
        "8ada07da5ee77dad3527bd7278fbd05ee1fc8a597813b216a871a2d7d64cc64f",
}
ASM_LIBS = {
    "asm-9.5.jar": "b62e84b5980729751b0458c534cf1366f727542bb8d158621335682a460f0353",
    "asm-tree-9.5.jar": "3c33a648191079aeaeaeb7c19a49b153952f9e40fe86fbac5205554ddd9acd94",
}
MOD_LIBS = {
    "!configanytime-3.0.jar": "29fe190f0d1bb0b3841b2b9f315a5d561cab9f587df6164a0205440540577575",
    "!mixinbooter-10.6.jar": "c74998ccd73e6722b2b1f0d236c7b9c0b34572a892a3810d5e49557d96a356bd",
    "CodeChickenLib-1.12.2-3.2.3.358-universal.jar": "5f8499f7ee2590e45110bbf296b2bf101aec15897e28d5e9759cf8f2387d8a74",
    "modularui-3.1.5.jar": "faed2f57c620b180f7730ea4767a7bfde7a54a94997626577ed53cd264616ce4",
    "theoneprobe-1.12-1.4.28.jar": "f3e5048dbe58f37f98f8130886ede880ac5b3333ee73cae2381c337e500c4bd1",
}
FORGE_HASH = "cd3fbf85d7ca744507fd6a37a41b90122d43e616a4f8962332b1b658655e8a64"
INPUT_HASH = "57a19c90d6580fa7c3af7aa184b2126814da2bd72d344488ee18defe23c3fe1a"
OUTPUT_HASH = "93252d31439c788ed6550c9cc6c95d5067580ebef92cff23f9633b9528b2e1ca"


def checked(path, expected, text=False):
    if not path.is_file():
        raise SystemExit(f"Missing required input: {path}")
    contents = path.read_bytes()
    if hashlib.sha256(contents).hexdigest() == expected:
        return path
    # RFG writes SRG mapping files using the local line separator.
    if text:
        lf = contents.replace(b"\r\n", b"\n")
        if expected in (hashlib.sha256(lf).hexdigest(),
                        hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest()):
            return path
    raise SystemExit(f"SHA-256 mismatch for {path}: expected {expected}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gradle-cache", type=Path, required=True, help="GRADLE_USER_HOME after the development build")
    parser.add_argument("--java-home", type=Path, required=True, help="JDK 17 home")
    parser.add_argument("--forge", type=Path, required=True, help="Forge 14.23.5.2860 universal jar")
    parser.add_argument("--mods", type=Path, required=True, help="Directory with the five support jars")
    parser.add_argument("--input", type=Path, required=True, help="August GregTech 1.9.0 development jar")
    parser.add_argument("--output", type=Path, required=True, help="Separate destination for production jar")
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("Choose a separate production jar destination.")
    original = checked(args.input, INPUT_HASH)
    forge = checked(args.forge, FORGE_HASH)
    mappings = [checked(args.gradle_cache / "caches" / name, digest, name.endswith(".srg"))
                for name, digest in MAPPING_INPUTS.items()]
    dependencies = [checked(args.mods / name, digest) for name, digest in MOD_LIBS.items()]
    gradle_lib = next(args.gradle_cache.glob("wrapper/dists/gradle-8.5-bin/*/gradle-8.5/lib"), None)
    if gradle_lib is None:
        parser.error(f"Gradle 8.5 wrapper distribution missing from {args.gradle_cache}.")
    asm = [checked(gradle_lib / name, digest) for name, digest in ASM_LIBS.items()]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    compile_path = os.pathsep.join(map(str, asm))
    suffix = ".exe" if os.name == "nt" else ""
    javac = args.java_home / "bin" / ("javac" + suffix)
    java = args.java_home / "bin" / ("java" + suffix)
    mapper = Path(__file__).with_name("ProductionNames.java")
    with tempfile.TemporaryDirectory(dir=args.output.parent) as directory:
        stage = Path(directory)
        subprocess.run([javac, "--release", "17", "-encoding", "UTF-8", "-cp", compile_path,
                        "-d", stage, mapper], check=True)
        output = stage / "production.jar"
        report = stage / "mappings.tsv"
        subprocess.run([java, "-Xmx2G", "-cp", os.pathsep.join([directory, compile_path]),
                        "ProductionNames", *mappings, forge, original, output, report, *dependencies], check=True)
        checked(output, OUTPUT_HASH)
        output.replace(args.output)
    print(f"Production jar verified: {args.output} ({OUTPUT_HASH})")


if __name__ == "__main__":
    main()
