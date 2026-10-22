#!/usr/bin/env bash
export FACEOFF_DATA_STORE=neon && python3 db/datasync.py pull --build && python3 viewer/build_bundle.py && python3 viewer/build_viewer.py public/index.html && python3 checks/page_smoke.py public/index.html && python3 context/context_export.py public && python3 viewer/sim_build.py public && python3 viewer/write_status.py public/status.json
