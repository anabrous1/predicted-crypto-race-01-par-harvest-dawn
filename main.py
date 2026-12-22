#!/usr/bin/env python3
"""Sandbox entrypoint for predicted-crypto-race-01.

The grading sandbox is offline and secret-free; the only scored artifact
this program produces is a byte-identical copy of PREDICTED.json (the
bind-by-receipt file linking this entry to the fresh predicted.gg agent
"Par Harvest Dawn") in the output directory. The live trading bot is
bot.py and runs on the entrant's own machine, never in the sandbox.
"""

import os
import shutil
import sys
from pathlib import Path


def output_dir():
    candidates = []
    env_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(Path("/output"))
    candidates.append(Path("."))
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write-probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            continue
    return Path(".")


def main():
    here = Path(__file__).resolve().parent
    source = here / "PREDICTED.json"
    if not source.is_file():
        source = Path("PREDICTED.json")
    target = output_dir() / "PREDICTED.json"
    shutil.copyfile(source, target)
    print(f"copied {source} -> {target} ({target.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
