#!/usr/bin/env python3
"""
site_build.py -- the Vercel build, one command (vercel.json's buildCommand is
capped at 256 characters). Runs, in order, stopping at the first failure:

  viewer/build_bundle.py               the data bundle
  viewer/build_viewer.py OUT/index.html the page
  checks/page_smoke.py OUT/index.html   the page script parses, the data is inlined
  context/context_export.py OUT         ctx/ team files
  viewer/sim_build.py OUT               sim/ simulator files (the full set)
  viewer/write_status.py OUT/status.json

USAGE (repo root):  python viewer/site_build.py OUT_DIR
Stdlib only.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def steps(out):
    page = os.path.join(out, "index.html")
    return [["viewer/build_bundle.py"], ["viewer/build_viewer.py", page], ["checks/page_smoke.py", page],
            ["context/context_export.py", out], ["viewer/sim_build.py", out],
            ["viewer/write_status.py", os.path.join(out, "status.json")]]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        raise SystemExit("usage: python viewer/site_build.py OUT_DIR")
    for step in steps(argv[0]):
        print(f"site_build: {' '.join(step)}", flush=True)
        rc = subprocess.call([sys.executable] + step, cwd=ROOT)
        if rc:
            return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
