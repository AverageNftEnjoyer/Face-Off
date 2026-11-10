# Site build time (2026-10-27)

The Vercel production build (`scripts/vercel-build.sh`, Hobby plan) took about 8 minutes.
This note says where the time went, what was changed, and what is left.

## Measured before the change

Local (Windows, 16 CPUs, so `sim_build` runs serially: there is no fork on Windows),
the same steps as the Vercel build, with `FACEOFF_DATA_STORE=neon` and a pinned
`FACEOFF_GENERATED_AT`. The output went to a scratch folder.

| Step | Before | After |
|---|---|---|
| `checks/header_trust.py` | 0.1 s | 0.1 s |
| `viewer/build_bundle.py` | 82.2 s | 37.7 s |
| `viewer/build_viewer.py` | 4.7 s | 4.7 s |
| `checks/page_smoke.py` | 1.6 s | 1.8 s |
| `context/context_export.py` | 4.9 s | 5.0 s |
| `viewer/sim_build.py` (full, 121 teams, 14,520 pairs) | 82.4 s | 34.3 s |
| `viewer/write_status.py` | 0.4 s | 0.4 s |
| `checks/public_files.py` | 5.1 s | 5.3 s |
| **Total** (without the pull) | **181 s** | **89 s** |

The GitHub runners (4 vCPU) show the same pattern. The daily refresh's bundle step took
97 s. CI's bundle took 163 s and its `sim_build --check` (3 teams) 10 s.

## The cause

Two of the eight steps took 90% of the time: the bundle and the simulator. Both run
`predictor.predict_match` about 13,000 to 14,500 times. Profiled, about 80% of each
prediction was two bisections:

- `flat_map_prob` (the flat per-map chance behind the BO1 and BO5 odds). It ran 6 times
  per prediction, each time with a fixed 200 steps, and called `series_scorelines` 15.5
  million times in one bundle.
- `_scoreline_maps` (the logit shift behind the scorelines). It also ran a fixed 200 steps.

Bisection on doubles stops changing `(lo, hi)` after about 55 to 67 steps. Every step
after that changed nothing, so about 70% of the work was wasted.

## The change (`model/predictor.py`)

1. Both bisections stop at the first step that leaves `(lo, hi)` unchanged. Each step is
   a function of `(lo, hi)` alone, so once a step changes nothing, no later step changes
   anything either. The result is exactly what all 200 steps return.
   `model/veto.py`'s bisection already stopped this way.
2. `predict_match` computed the flat chance of each confidence-band edge twice (once for
   BO1, once for BO5). It now computes each once and reuses it. The arithmetic is the
   same.

The veto-cache fingerprint (`viewer/veto_cache.py`) does not cover these functions, so
the published `data/veto_dist_cache.json` still hits. This was checked against the
file's header.

**Side effect.** `ledger_contract.model_version()` hashes `model/predictor.py`, as it does
for any edit to that file. On the next daily refresh, `ledger_record` therefore
re-records the open (unplayed) calls as "re-published: state, model or calibration
changed", with identical probabilities. That is a handful of entries, once.

## Values are identical (CLAUDE.md "Build for scale", rule 5)

- Before and after builds on the same data, byte-compared: `data-bundle.json` (14.5 MB),
  `notes-inputs.json` and `ledger-inputs.json` are identical. The whole output tree is
  also identical: 1,739 files, covering `index.html`, `pairs/`, `ctx/`, `sim/`, `notes/`,
  `img/` and `status.json`.
- A scratch fuzz compared the old and new functions on 15,030 inputs and found 0
  mismatches. The inputs were random and skewed probabilities, plus the edge values 0, 1,
  1e-300, 5e-324, NaN, below 0 and above 1, for BO1/3/5, and random map logits for
  `_scoreline_maps`.
- The page size is unchanged: 4.2 MB, 0.92 MB gzip.

## Build log timings (`scripts/vercel-build.sh`)

The same steps run in the same order, and the first failure still stops the build.
`checks/header_trust.py` is still first and `checks/public_files.py public` still last.
Each step now prints `build step: <command> <N>s (exit <rc>)`. After the first step, one
line prints the machine's CPU count, the CPUs the process may use, and the cgroup CPU
quota. That line can never fail the build. The next Vercel deploy log therefore shows
where Vercel's own time goes. Nothing could be read from Vercel here: no CLI or token is
on this machine.

## Estimate for Vercel

The compute steps take about 90 s less locally (181 s to 89 s). On a 4 vCPU build
machine the bundle should drop from about 2 to 2.5 min to under 1 min. The simulator is
parallel there, so it was already shorter than its local serial time and saves less. A
reasonable expectation is **8 min down to about 5 to 6 min**. The rest is outside these
scripts: clone, the pip install, building the `api/` function, and uploading 1,739
output files (44 MB). The new step lines will show the real split.

## Found, not changed (largest expected saving first)

1. **Stop building the site twice.** Every daily refresh already builds the bundle and
   the page on GitHub Actions, then calls the deploy hook, and Vercel builds everything
   again from Neon. Actions could instead run `vercel build` + `vercel deploy --prebuilt`.
   Vercel's build would then be close to zero: it would only upload. This needs a
   `VERCEL_TOKEN` secret and a change to the deploy step of the workflows that deploy.
   Jack's call. **Done 2026-10-27, taken back 2026-10-28** (building on GitHub cost Actions
   minutes; Vercel's own build is ~2 min). Its design doc, build-once-2026-10-27.md, was removed
   on 2026-11-10 and is in git history.
2. **Parallel predictions in the bundle.** `build_data` makes its ~12,900 predictions
   serially, while the simulator already forks one worker per CPU. Splitting them across
   a fork pool would save maybe another 20 to 30 s on 4 CPUs. `predict()` writes to
   module state (`VD_JOBS`, `PUBLISHED_INPUTS`) in order, so the merge needs care and its
   own identity proof. Not done here.
3. **Prediction cache across builds.** Most of the 12,900 inputs are point-in-time
   history and do not change from one build to the next. A content-addressed cache like
   the veto cache (key = the input, fingerprint = `model_version`) would skip most of
   them. It would be a new data file that grows per match (shard it, CLAUDE.md "Build for
   scale"). Larger change, not done.
4. **Pool sizing.** `sim_build` uses `os.cpu_count()` and the veto pool uses
   `Pool()`'s default. If Vercel's container reports the host's CPUs rather than its
   quota, the workers oversubscribe. The new `build machine:` line will show it. If the
   numbers differ, size both pools from `os.sched_getaffinity(0)` or the cgroup quota.
   That change does not move any value.
5. **The install command.** `pip install -r requirements.txt` (psycopg) runs on every
   build. It takes a few seconds and is needed for `datasync pull`. A Vercel setting
   could cache it, but the expected saving is small.

Not causes: `datasync pull --build` downloads 40 files (9.9 MB raw). A build opens only
41 cached pages, each one fetched from Neon on demand. On GitHub the veto cache was warm:
12,386 of 13,141 hits, with the misses computed in 9 s.
