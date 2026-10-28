#!/usr/bin/env bash
# The Vercel site build (vercel.json buildCommand). Steps run in order and the first failure
# stops the build (the last good deployment keeps serving). Each step prints its own time to the
# build log ("build step: ... Ns"), and the machine's CPU count is printed once (sim_build and the
# veto pool size their workers from it): docs/research/build-time-2026-10-27.md.
#
# FACEOFF_PREBUILT=1 (set only by scripts/deploy-site.sh, around `vercel build` on a GitHub runner
# that has already built public/: docs/research/build-once-2026-10-27.md): the site is not built
# again, only checked. The same checks as the full build run on the folder that is uploaded:
# header_trust first, page_smoke, public_files last. A missing page fails, so a prebuilt deploy
# never uploads an empty site. Vercel's own builds never set it (git pushes, the deploy hook).
step() { local t0=$SECONDS rc; "$@"; rc=$?; echo "build step: $* $((SECONDS - t0))s (exit $rc)"; return $rc; }
if [ "${FACEOFF_PREBUILT:-}" = "1" ]; then
  step python3 checks/header_trust.py && { [ -s public/index.html ] && [ -s public/status.json ] && [ -s viewer/notes-inputs.json ] || { echo "prebuilt: public/index.html, public/status.json or viewer/notes-inputs.json is missing: build the site first (scripts/deploy-site.sh build)"; false; }; } && step python3 checks/page_smoke.py public/index.html && step python3 checks/public_files.py public
  exit $?
fi
export FACEOFF_DATA_STORE=neon
step python3 checks/header_trust.py && { python3 -c "import os; a = getattr(os, 'sched_getaffinity', None); q = open('/sys/fs/cgroup/cpu.max').read().split() if os.path.exists('/sys/fs/cgroup/cpu.max') else []; print('build machine:', os.cpu_count(), 'CPUs,', len(a(0)) if a else '?', 'usable, cgroup cpu.max', ' '.join(q) or 'none')" || true; } && step python3 db/datasync.py pull --build && step python3 viewer/build_bundle.py && step python3 viewer/build_viewer.py public/index.html && step python3 checks/page_smoke.py public/index.html && step python3 context/context_export.py public && step python3 viewer/sim_build.py public && step python3 viewer/write_status.py public/status.json && step python3 checks/public_files.py public
