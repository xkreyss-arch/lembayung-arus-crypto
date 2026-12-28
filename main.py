#!/usr/bin/env python3
"""Entrypoint: copy the bind receipt file to the grader output directory.

The sandbox runs this file offline with no arguments. The output directory
comes from MAKEFUN_OUTPUT_DIR when set, else /output. An explicit first
argument overrides both, which keeps local checks simple. Source paths are
resolved from this file's location, never from the working directory.
"""

import os
import shutil
import sys
from pathlib import Path


def output_dir(argv):
    if len(argv) > 1 and argv[1]:
        return Path(argv[1])
    env = os.environ.get("MAKEFUN_OUTPUT_DIR", "").strip()
    if env:
        return Path(env)
    return Path("/output")


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    here = Path(__file__).resolve().parent
    source = here / "PREDICTED.json"
    target_dir = output_dir(argv)
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target_dir / "PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
