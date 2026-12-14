#!/usr/bin/env python3
"""Wrap the unmodified official OneZeroMiner Windows release as a RigeOS R-scripts ZIP.

Uses rigeos-win-miner-sdk >= 1.1.0 (tools/rigeos_pack.py) to pack and verify.
Note: official onezerominer Windows ZIPs store member paths with Windows backslashes ("\\").
This script normalizes only the ZIP path separators in a temporary copy for `pack` while
keeping the binary byte-identical, then runs `verify` against the untouched official ZIP.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Optional, Tuple
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
RELEASE = json.loads((HERE / "release.json").read_text(encoding="utf-8"))


# release.json 的 version 可带 -rN 后缀（同一官方版本的 R-script 修订，如 2.22.5-r1）。
# SDK 的 pack 只接受官方版本 + --revision N，这里拆开；官方版本仍须与 upstream.tag 一致。
REVISION_RE = re.compile(r"^(.+)-r([1-9][0-9]*)$")


def package_version() -> Tuple[str, int]:
    m = REVISION_RE.match(RELEASE["version"])
    base, revision = (m.group(1), int(m.group(2))) if m else (RELEASE["version"], 0)
    tag = RELEASE["upstream"]["tag"]
    if base != (tag[1:] if tag.startswith("v") else tag):
        sys.exit(f"release.json version {RELEASE['version']} does not match upstream tag {tag}")
    return base, revision


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_upstream(path: Optional[Path], output_dir: Path) -> Path:
    upstream = RELEASE["upstream"]
    if path is None:
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / Path(upstream["url"]).name
        if not path.exists():
            req = urllib.request.Request(upstream["url"], headers={"User-Agent": "onezerominer-rigeos-pack"})
            with urllib.request.urlopen(req, timeout=300) as r:
                path.write_bytes(r.read())
    actual = sha256_file(path)
    if actual != upstream["sha256"]:
        sys.exit(f"upstream SHA-256 mismatch for {path}: expected {upstream['sha256']}, got {actual}")
    return path


def normalize_zip_separators(source: Path, dest: Path) -> None:
    with zipfile.ZipFile(source, "r") as zin, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            if info.is_dir():
                continue
            fixed = info.filename.replace("\\", "/")
            zout.writestr(fixed, zin.read(info))


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--sdk", type=Path, default=HERE.parent / "rigeos-win-miner-sdk",
                     help="Path to rigeos-win-miner-sdk checkout (SDK >= 1.1.0)")
    cli.add_argument("--output", type=Path, default=HERE / "dist", help="Output directory for wrapped ZIP")
    cli.add_argument("--upstream", type=Path, help="Local copy of official onezerominer-win64-X.zip")
    cli.add_argument("--revision", type=int, help="R-script revision N for -rN suffix (default: from release.json version)")
    cli.add_argument("--verify", type=Path, help="Verify an existing wrapped ZIP instead of packing")
    cli.add_argument("--public-url", help="Anonymous GitHub Release URL to download back and verify")
    opt = cli.parse_args()

    sdk_tool = opt.sdk / "tools" / "rigeos_pack.py"
    if not sdk_tool.is_file():
        sys.exit(f"rigeos_pack.py not found at {sdk_tool}; pass --sdk <rigeos-win-miner-sdk>")

    base_version, revision = package_version()
    if opt.revision is not None and opt.revision != revision:
        sys.exit(f"--revision {opt.revision} conflicts with release.json version {RELEASE['version']}")

    upstream = RELEASE["upstream"]
    if opt.verify:
        cmd = [sys.executable, str(sdk_tool), "verify", str(opt.verify), "--repo", RELEASE["repo"]]
        if opt.upstream:
            cmd += ["--official", str(opt.upstream), "--official-exe", upstream["exe"]]
        if opt.public_url:
            cmd += ["--public-url", opt.public_url]
        subprocess.run(cmd, check=True)
        return

    source = ensure_upstream(opt.upstream, opt.output)
    wrapped_zip = opt.output / f"{RELEASE['miner']}-rigeos-win-{RELEASE['version']}.zip"

    with tempfile.TemporaryDirectory(prefix="onezero-norm-") as tmp:
        norm_zip = Path(tmp) / source.name
        normalize_zip_separators(source, norm_zip)
        norm_exe = upstream["exe"].replace("\\", "/")
        cmd = [
            sys.executable, str(sdk_tool), "pack",
            "--official", str(norm_zip),
            "--official-exe", norm_exe,
            "--miner", RELEASE["miner"],
            "--version", base_version,
            "--scripts", str(HERE / "onezerominer"),
            "--runtime", str(HERE / "runtime.json"),
            "--repo", RELEASE["repo"],
            "--output", str(opt.output),
        ]
        for coin in RELEASE["coins"]:
            cmd += ["--coin", coin]
        for inc in upstream.get("includes", []):
            cmd += ["--include", inc.replace("\\", "/")]
        if revision > 0:
            cmd += ["--revision", str(revision)]
        subprocess.run(cmd, check=True)

    # Final verification directly against the untouched official ZIP.
    subprocess.run([
        sys.executable, str(sdk_tool), "verify", str(wrapped_zip),
        "--official", str(source),
        "--official-exe", upstream["exe"],
        "--repo", RELEASE["repo"],
    ], check=True)


if __name__ == "__main__":
    main()
