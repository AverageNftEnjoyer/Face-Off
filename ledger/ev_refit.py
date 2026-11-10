#!/usr/bin/env python3
"""
ev_refit.py -- the rating rules' learning loop (owner decision 2026-11-10; docs/live-edge/plays-record.md).

The live engine rates every match from engine/ev_table.json (engine/live_ev.py) and logs what it said at fixed moments
(ev_moments) and what it posted (edge_alerts). This module learns from those rows once they are graded
(ledger/plays_record.py: Polymarket's settlement, checked against our results), and proposes a new rules version only
when it beats the one in force on later rows it never saw.

  minimums   nothing is fitted until there are MIN_MOMENTS settled moments from MIN_MATCHES matches; a situation's row
             is refitted only with MIN_SIT_MATCHES matches in it; the thresholds (z, the amber +points bar) move only
             with MIN_PLAYS settled plays. Below the first: status "not enough plays", and nothing else happens.
  fit        per situation, the table's row is the prior (its beta and covariance hold all earlier evidence: no fade,
             ever) and the new rows update it: the posterior mode of the logistic model the engine uses
             (logit P = logit(price) + x.beta), by damped Newton steps checked for convergence; the new covariance is
             the inverse Hessian there. Each match counts once per situation (its rows share the weight). Only rows the
             table has not absorbed (after `absorbed_through`) and before the cut-off D are used.
  thresholds with enough plays, z (the green safety margin) and the amber bar are chosen from a small fixed grid on the
             same pre-D rows, by outcome minus price per post (at least MIN_POSTS_FIT posts).
  gate       walk-forward, as ADR-L6: D splits the matches in time (the last HOLDOUT share held out). On the held-out
             moments both versions decide what they would have posted (green; amber at the bar; the price passed the
             quality test; pre-match only within the alert window; one play per match and side, the first), paired by
             match. Accepted only if (1) mean outcome minus price per match is higher with its 90% interval above zero,
             (2) the estimate's log loss on the held-out rows is no worse, (3) posts fall by no more than half.
  registry   engine/ev_rules_registry.json: every version applied (its full table, parent, fit window, counts, gate),
             the one in force, and rollback to the parent. A version is applied only by hand (--apply), because the
             table ships with the engine (commit + engine/deploy/deploy.sh); the daily refresh's evening run only writes
             the report (data/ev_rules_report.json: the latest result and the last HISTORY_MAX decisions).

Never: refit on research's forward_reserved data (it is not in these tables), tune on the rows that judge it, or age
history. Pure but `main`; stdlib only (the read goes through plays_record.read_inputs).

USAGE (repo root):
  python ledger/ev_refit.py                     the report (reads Neon read-only; writes data/ev_rules_report.json)
  python ledger/ev_refit.py --inputs FILE       the same from a saved queries.plays_inputs() JSON (fixtures)
  python ledger/ev_refit.py --apply             also apply an accepted candidate: engine/ev_table.json + the registry
  python ledger/ev_refit.py --rollback          put the in-force version's parent back
"""
import argparse
import hashlib
import json
import math
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402
import live_ev  # noqa: E402
import plays_record as PR  # noqa: E402

MIN_MOMENTS, MIN_MATCHES = 300, 40      # any refit
MIN_SIT_MATCHES = 30                    # a situation's row
MIN_PLAYS = 60                          # a threshold change
HOLDOUT = .30                           # the latest share of matches that judges a candidate
Z_GRID = (1.282, 1.645, 1.96)
BAR_GRID = (.01, .02, .03, .04)
MIN_POSTS_FIT = 10
CI_Z = 1.645                            # 90% two-sided
POSTS_KEEP = .5
ALERT_WINDOW_MIN = 180                  # live_alerts.WINDOW_H: pre-match posts only within 3 h of the start
NEWTON_MAX, NEWTON_TOL = 50, 1e-8
HISTORY_MAX = 100
SCHEMA = 1
REPORT_PATH = os.path.join(paths.DATA, "ev_rules_report.json")
REGISTRY_PATH = os.path.join(paths.ROOT, "engine", "ev_rules_registry.json")
NOT_ENOUGH = "not enough plays"


# ---- small linear algebra (dimensions <= 15) ----
def _inv(a):
    n = len(a)
    m = [list(map(float, row)) + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12:
            raise ArithmeticError("singular")
        m[c], m[p] = m[p], m[c]
        d = m[c][c]
        m[c] = [v / d for v in m[c]]
        for r in range(n):
            if r != c and m[r][c]:
                f = m[r][c]
                m[r] = [v - f * w for v, w in zip(m[r], m[c])]
    return [row[n:] for row in m]


def _mv(a, v):
    return [sum(x * y for x, y in zip(row, v)) for row in a]


# ---- rows ----
def _t(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def feature_row(x, sit):
    """The rating's input row for a situation, rebuilt from the focus side's logged moment (live_ev._rate)."""
    if sit == "pre":
        r = {"bo": x.get("bo")}
        if x.get("model_prob") is not None:
            r.update({"m": x["model_prob"], "mlo": x.get("model_lo"), "mhi": x.get("model_hi")})
        return r
    return {"B": x.get("baseline"), "dog": bool(x.get("dog"))}


def settled_moments(training):
    """The settled moment rows with a book, keyed for pairing: {(match_key, moment): {side: row}}, plus match starts."""
    by, starts = {}, {}
    for r in training:
        if r["kind"] != "moment" or r["outcome"] is None or r.get("ask") is None or r.get("bid") is None:
            continue
        by.setdefault((r["match_key"], r["moment"]), {})[r["side"]] = r
        starts.setdefault(r["match_key"], r.get("start") or r["at"])
    return by, starts


def _focus_rows(by, t, keep):
    """[(sit, match_key, feature row with p, outcome of the focus team)] of the moments `keep` accepts."""
    out = []
    for (k, mo), sides in by.items():
        for x in sides.values():
            if x.get("focus") != x["side"] or x["sit"] not in t["sits"] or x.get("mid") is None or not keep(x):
                continue
            out.append((x["sit"], k, dict(feature_row(x, x["sit"]), p=x["mid"]), x["outcome"]))
    return out


# ---- the fit ----
def fit_row(s, obs):
    """Posterior mode of one situation's row given obs [(row, y, w)], its prior the row itself. -> (row, info)."""
    spec, c = s["spec"], s["c"]
    b0, P0 = list(s["beta"]), _inv(s["cov"])
    X = [[live_ev.X[k](r, c) for k in spec] for r, _, _ in obs]
    off = [live_ev.logit(r["p"]) for r, _, _ in obs]
    ys, ws = [y for _, y, _ in obs], [w for _, _, w in obs]

    def obj(b):
        nll = 0.0
        for x, o, y, w in zip(X, off, ys, ws):
            e = o + sum(bi * xi for bi, xi in zip(b, x))
            nll += w * (math.log1p(math.exp(-abs(e))) + max(e, 0) - y * e)
        d = [bi - b0i for bi, b0i in zip(b, b0)]
        return nll + .5 * sum(di * v for di, v in zip(d, _mv(P0, d)))

    b, n = list(b0), len(b0)
    for it in range(1, NEWTON_MAX + 1):
        g = _mv(P0, [bi - b0i for bi, b0i in zip(b, b0)])
        H = [row[:] for row in P0]
        for x, o, y, w in zip(X, off, ys, ws):
            p = live_ev.expit(o + sum(bi * xi for bi, xi in zip(b, x)))
            for i in range(n):
                g[i] += w * (p - y) * x[i]
                for j in range(n):
                    H[i][j] += w * p * (1 - p) * x[i] * x[j]
        step = _mv(_inv(H), g)
        f0, a = obj(b), 1.0
        while a > 1e-6:                               # damped: halve until the objective does not rise
            nb = [bi - a * si for bi, si in zip(b, step)]
            if obj(nb) <= f0 + 1e-12:
                break
            a /= 2
        b = nb
        if max(abs(a * si) for si in step) < NEWTON_TOL:
            cov = _inv(H)
            return (dict(s, beta=b, cov=cov, n=s.get("n", 0) + len(obs), rows=s.get("rows", 0) + len(obs)),
                    {"iterations": it, "converged": True})
    return s, {"iterations": NEWTON_MAX, "converged": False}


# ---- what a version would have posted ----
def posts(t, by, keys):
    """{(match_key, side): (time, outcome minus price)} the version would have posted on the moments of `keys` (match
    keys): green, or amber at its bar; quality passed; pre-match only within the alert window; the first per side."""
    bar, out = live_ev.bar(t), {}
    for (k, mo), sides in sorted(by.items(), key=lambda kv: min(r["at"] for r in kv[1].values())):
        if k not in keys:
            continue
        for side, x in sides.items():
            sit, focus = x["sit"], x.get("focus")
            if (k, side) in out or sit not in t["sits"] or focus not in sides or not x.get("quality"):
                continue
            if sit == "pre" and (x.get("mins_from_start") is None or x["mins_from_start"] < -ALERT_WINDOW_MIN):
                continue
            fx = sides[focus]
            role = "focus" if side == focus else "other"
            ask, bid, rate = x["ask"], x["bid"], x.get("fee_rate") or t.get("fee_rate", live_ev.FEE_RATE)
            half = (ask - bid) / 2
            row = dict(feature_row(fx, sit), p=(ask - half) if role == "focus" else 1 - (ask - half))
            try:
                word = live_ev.rating(t, sit, row, role, ask, half, rate)
                est = live_ev.estimate(t, sit, row, role)[0]
            except (ArithmeticError, KeyError, TypeError, ValueError):
                continue
            net = ask + live_ev.fee(ask, rate)
            if word == "green" or (word == "amber" and est - net >= bar):
                out[(k, side)] = (x["at"], x["outcome"] - net)
    return out


def log_loss(t, rows):
    """Per-match weighted log loss of the focus estimate on [(sit, match, row, y)] (rows of a situation the table has)."""
    cnt = {}
    for sit, k, _, _ in rows:
        cnt[(sit, k)] = cnt.get((sit, k), 0) + 1
    tot = wsum = 0.0
    for sit, k, r, y in rows:
        p = min(max(live_ev.estimate(t, sit, r, "focus")[0], 1e-6), 1 - 1e-6)
        w = 1 / cnt[(sit, k)]
        tot += -w * (y * math.log(p) + (1 - y) * math.log(1 - p))
        wsum += w
    return tot / wsum if wsum else None


def gate(cur, cand, by, hold):
    """The walk-forward test on the held-out matches `hold`. -> dict with every number and `accept`."""
    pc, pn = posts(cur, by, hold), posts(cand, by, hold)
    per = {}
    for (k, _), (_, v) in pc.items():
        per.setdefault(k, [0.0, 0.0])[0] += v
    for (k, _), (_, v) in pn.items():
        per.setdefault(k, [0.0, 0.0])[1] += v
    d = [b - a for a, b in per.values()]
    n = len(d)
    mean = sum(d) / n if n else None
    se = math.sqrt(sum((x - mean) ** 2 for x in d) / (n - 1) / n) if n > 1 else None
    lo = None if se is None else mean - CI_Z * se
    rows = _focus_rows(by, cur, lambda x: x["match_key"] in hold)
    rows = [r for r in rows if r[0] in cand["sits"]]
    ll_cur, ll_new = log_loss(cur, rows), log_loss(cand, rows)
    checks = {"omp_ci_above_zero": lo is not None and lo > 0,
              "log_loss_no_worse": ll_cur is not None and ll_new is not None and ll_new <= ll_cur + 1e-12,
              "posts_kept": len(pn) >= POSTS_KEEP * len(pc)}
    return {"matches": len(hold), "paired_matches": n, "posts_current": len(pc), "posts_candidate": len(pn),
            "omp_current": _r(sum(v for _, v in pc.values())), "omp_candidate": _r(sum(v for _, v in pn.values())),
            "diff_mean": _r(mean), "diff_ci90": [_r(lo), _r(None if se is None else mean + CI_Z * se)],
            "log_loss_current": _r(ll_cur, 6), "log_loss_candidate": _r(ll_new, 6), "checks": checks,
            "accept": all(checks.values())}


def _r(x, d=5):
    return None if x is None else round(x, d)


def refit(inp, table, events=None, today=None):
    """One pass. -> the report: status, counts, and when the minimums are met the candidate (its table under
    "candidate_table") and the gate. Pure."""
    today = today or datetime.now(timezone.utc).date().isoformat()
    tr = PR.training(inp, events)
    by, starts = settled_moments(tr)
    n_mom = sum(len(v) for v in by.values())
    plays = [r for r in tr if r["kind"] == "play" and r["outcome"] is not None]
    rep = {"schema": SCHEMA, "as_of": today, "rules_in_force": live_ev.rules_version(table),
           "settled_moments": n_mom, "matches": len(starts), "settled_plays": len(plays),
           "minimums": {"moments": MIN_MOMENTS, "matches": MIN_MATCHES, "plays_for_thresholds": MIN_PLAYS,
                        "matches_per_situation": MIN_SIT_MATCHES}}
    if n_mom < MIN_MOMENTS or len(starts) < MIN_MATCHES:
        rep["status"] = NOT_ENOUGH
        rep["detail"] = (f"{n_mom} settled moments from {len(starts)} matches; a refit needs {MIN_MOMENTS} "
                         f"from {MIN_MATCHES}")
        return rep
    order = sorted(starts, key=lambda k: starts[k])
    cut = order[int(len(order) * (1 - HOLDOUT))]
    D = starts[cut]
    hold = {k for k in order if starts[k] >= D}
    absorbed = table.get("absorbed_through")
    fit_keys = {k for k in order if starts[k] < D and (absorbed is None or starts[k] > absorbed)}
    rows = _focus_rows(by, table, lambda x: x["match_key"] in fit_keys)
    cand = json.loads(json.dumps(table))
    sits = {}
    for sit in table["sits"]:
        mine = [(r, y, k) for s, k, r, y in rows if s == sit]
        ms = {k for _, _, k in mine}
        if len(ms) < MIN_SIT_MATCHES:
            sits[sit] = {"matches": len(ms), "refit": False, "why": f"under {MIN_SIT_MATCHES} matches"}
            continue
        cnt = {}
        for _, _, k in mine:
            cnt[k] = cnt.get(k, 0) + 1
        try:
            row, info = fit_row(table["sits"][sit], [(r, y, 1 / cnt[k]) for r, y, k in mine])
        except ArithmeticError as e:
            sits[sit] = {"matches": len(ms), "refit": False, "why": f"fit failed ({e})"}
            continue
        sits[sit] = dict(info, matches=len(ms), rows=len(mine), refit=info["converged"])
        if info["converged"]:
            cand["sits"][sit] = row
    thr = {"changed": False}
    fit_plays = [r for r in plays if r["match_key"] in fit_keys]
    if len(plays) >= MIN_PLAYS:
        best = None
        for z in Z_GRID:
            for b in BAR_GRID:
                t2 = dict(cand, z=z, min_points=b)
                ps = posts(t2, by, fit_keys)
                if len(ps) >= MIN_POSTS_FIT:
                    v = sum(o for _, o in ps.values()) / len(ps)
                    if best is None or v > best[0]:
                        best = (v, z, b, len(ps))
        if best and (best[1], best[2]) != (table.get("z", live_ev.Z), live_ev.bar(table)):
            cand["z"], cand["min_points"] = best[1], best[2]
            thr = {"changed": True, "z": best[1], "min_points": best[2], "fit_omp_per_post": _r(best[0]),
                   "fit_posts": best[3]}
    else:
        thr["why"] = f"{len(plays)} settled plays; thresholds move only with {MIN_PLAYS}"
    rep.update({"cut_off": D, "fit_matches": len(fit_keys), "holdout_matches": len(hold), "fit_plays": len(fit_plays),
                "situations": sits, "thresholds": thr})
    if not any(v.get("refit") for v in sits.values()) and not thr["changed"]:
        rep["status"] = "no change"
        rep["detail"] = "no situation had enough new matches and the thresholds stay"
        return rep
    cand["absorbed_through"] = D
    cand["table_version"] = f"{today}.{hashlib.sha256(json.dumps(cand['sits'], sort_keys=True).encode()).hexdigest()[:6]}"
    cand["parent"] = table.get("table_version")
    g = gate(table, cand, by, hold)
    rep["gate"] = g
    rep["candidate"] = live_ev.rules_version(cand)
    rep["status"] = "accepted (apply by hand)" if g["accept"] else "rejected"
    rep["candidate_table"] = cand
    return rep


# ---- registry and files ----
def load_registry(path=REGISTRY_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def apply(rep, table, table_path, registry_path, now):
    """Write an accepted candidate as the table in force and log it in the registry (version 0: the table it replaces)."""
    if rep.get("status") != "accepted (apply by hand)":
        raise SystemExit(f"--apply: nothing to apply (status: {rep.get('status')})")
    reg = load_registry(registry_path) or {"schema": SCHEMA, "versions": [], "in_force": None}
    if not reg["versions"]:
        reg["versions"].append({"rules_version": live_ev.rules_version(table), "table_version": table["table_version"],
                                "parent": None, "at": now, "decision": "starting table", "table": table})
    cand = rep["candidate_table"]
    reg["versions"].append({"rules_version": rep["candidate"], "table_version": cand["table_version"],
                            "parent": live_ev.rules_version(table), "at": now, "decision": "accepted",
                            "cut_off": rep["cut_off"], "fit_matches": rep["fit_matches"],
                            "holdout_matches": rep["holdout_matches"], "situations": rep["situations"],
                            "thresholds": rep["thresholds"], "gate": rep["gate"], "table": cand})
    reg["in_force"] = rep["candidate"]
    _write_json(table_path, cand)
    _write_json(registry_path, reg)
    return reg


def rollback(table, table_path, registry_path, now):
    reg = load_registry(registry_path)
    cur = next((v for v in (reg or {}).get("versions", []) if v["rules_version"] == live_ev.rules_version(table)), None)
    par = cur and next((v for v in reg["versions"] if v["rules_version"] == cur["parent"]), None)
    if not par:
        raise SystemExit("--rollback: the version in force has no parent in the registry")
    reg["versions"].append({"rules_version": par["rules_version"], "table_version": par["table_version"],
                            "parent": cur["rules_version"], "at": now, "decision": "rollback", "table": par["table"]})
    reg["in_force"] = par["rules_version"]
    _write_json(table_path, par["table"])
    _write_json(registry_path, reg)
    return reg


def write_report(rep, path=REPORT_PATH):
    """The report file: the latest pass (without the candidate's table) and the last HISTORY_MAX decisions, one line
    each; rewritten only when it changes. Growth: capped."""
    slim = {k: v for k, v in rep.items() if k != "candidate_table"}
    old = None
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        pass
    hist = list((old or {}).get("history") or [])
    line = {"as_of": rep["as_of"], "status": rep["status"], "rules_in_force": rep["rules_in_force"],
            "candidate": rep.get("candidate"), "settled_moments": rep["settled_moments"], "matches": rep["matches"],
            "settled_plays": rep["settled_plays"]}
    if not hist or {k: v for k, v in hist[-1].items() if k != "as_of"} != {k: v for k, v in line.items() if k != "as_of"}:
        hist.append(line)
    doc = dict(slim, history=hist[-HISTORY_MAX:])
    if old is not None and {k: v for k, v in old.items() if k != "as_of"} == {k: v for k, v in doc.items() if k != "as_of"}:
        return False
    _write_json(path, doc)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--inputs", help="a saved queries.plays_inputs() JSON instead of Neon")
    ap.add_argument("--table", default=live_ev.TABLE_PATH)
    ap.add_argument("--registry", default=REGISTRY_PATH)
    ap.add_argument("--report", default=REPORT_PATH, help="where the report goes ('-': print only)")
    ap.add_argument("--today", help="YYYY-MM-DD (fixtures)")
    ap.add_argument("--apply", action="store_true", help="apply an accepted candidate (by hand only)")
    ap.add_argument("--rollback", action="store_true", help="put the in-force version's parent back")
    a = ap.parse_args(argv)
    table = live_ev.load_table(a.table)
    if table is None:
        raise SystemExit(f"no readable table at {a.table}")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if a.rollback:
        rollback(table, a.table, a.registry, now)
        print(f"rolled back; in force now: {live_ev.rules_version(live_ev.load_table(a.table))}")
        return 0
    if a.inputs:
        with open(a.inputs, encoding="utf-8") as f:
            inp = json.load(f)
    else:
        inp = PR.read_inputs()
    rep = refit(inp, table, PR._bundle_events(), a.today)
    print(f"ev rules refit: {rep['status']}" + (f" ({rep['detail']})" if rep.get("detail") else "")
          + (f"; candidate {rep['candidate']}: {json.dumps(rep['gate'])}" if rep.get("gate") else ""))
    if a.report != "-":
        print("report written" if write_report(rep, a.report) else "report unchanged")
    if a.apply:
        apply(rep, table, a.table, a.registry, now)
        print(f"applied {rep['candidate']}: commit engine/ev_table.json + engine/ev_rules_registry.json, then deploy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
