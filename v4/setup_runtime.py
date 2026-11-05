"""Rebuild the optional Windows TTS runtime without committing binaries to Git."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

BASE = Path(__file__).resolve().parent
REPOSITORY = BASE / "runtime" / "GPT-SoVITS"
PYTHON = BASE / "runtime" / "python-env" / "Scripts" / "python.exe"
UPSTREAM_COMMIT = "6a1ece89928f6e5042a3ae0e092c2f47bdbae596"


def run(*args):
    subprocess.run([str(a) for a in args], check=True, cwd=BASE)


def check():
    # Checks file availability only: no download, API request or inference.
    if not PYTHON.is_file():
        raise FileNotFoundError("Missing runtime/python-env; run setup_runtime.py with Python 3.12.")
    commit = subprocess.check_output(
        ["git", "-C", str(REPOSITORY), "rev-parse", "HEAD"], text=True).strip()
    if commit != UPSTREAM_COMMIT:
        raise RuntimeError("Unexpected GPT-SoVITS revision; existing checkout was preserved.")
    from tts_backend import preflight
    preflight()
    print("TTS source, environment executable, voice weights and reference files are present.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check local files without installing anything")
    args = parser.parse_args()
    if args.check:
        check()
        return
    if os.name != "nt" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use Windows Python 3.12 with Tkinter: py -3.12 v4/setup_runtime.py")
    (BASE / "runtime").mkdir(exist_ok=True)
    if not REPOSITORY.exists():
        run("git", "clone", "--depth", "1", "--branch", "20250422v4",
            "https://github.com/RVC-Boss/GPT-SoVITS.git", REPOSITORY)
    commit = subprocess.check_output(
        ["git", "-C", str(REPOSITORY), "rev-parse", "HEAD"], text=True).strip()
    if commit != UPSTREAM_COMMIT:
        raise RuntimeError("Unexpected upstream revision; refusing to overwrite the existing runtime.")
    if not PYTHON.exists():
        run(sys.executable, "-m", "venv", PYTHON.parents[1])
    run(PYTHON, "-m", "pip", "install", "--no-cache-dir", "torch==2.6.0", "torchaudio==2.6.0",
        "--index-url", "https://download.pytorch.org/whl/cu124")
    run(PYTHON, "-m", "pip", "install", "--no-cache-dir", "-r", BASE / "runtime-requirements.txt")
    run(PYTHON, BASE / "patch_runtime.py")
    run(PYTHON, BASE / "download_models.py")
    run(PYTHON, "-m", "pip", "check")
    print("Runtime installed. Place your own voice weights and reference WAV under v4/秧秧_ZH.")
    print("Then run: py -3.12 v4/setup_runtime.py --check (from the project root).")


if __name__ == "__main__":
    main()
