"""`cgd replay`: rebuild a country from its profile, approved records and snapshots, without the agent.

The replay runs in a separate output root (same countries folder, same snapshots), so the
original build is untouched. Weather cutouts are too large to snapshot; a cutout whose hash
matches the original manifest is linked instead of downloaded again. `--compare` then
checks every stage: text outputs (CSV, JSON) must be identical; network files are not
bit-identical across solver versions, so they are compared through their stage summaries,
dispatch within tolerances (objective to 1e-6 relative, shedding to 1 MWh).
"""

from dataclasses import replace
from pathlib import Path

from . import runner
from .types import STAGES, Paths
from .util import digest, link_missing, load_json, save_json, stamp

OBJECTIVE_RTOL, SHED_MWH = 1e-6, 1.0
NUMERIC_RTOL = 1e-6
IGNORE = {"archived_sources"}  # facts about the run, not the result


def replay_settings(settings, root):
    """The same settings with outputs under the replay root."""
    return replace(settings, out=Path(root))


def start(settings, iso3, root, run=False):
    """Prepare a replay root (approved records required) and, with `run`, rebuild every year in it."""
    paths, profile, records = runner.context(settings, iso3, strict=True)
    rs = replay_settings(settings, root)
    linked = []
    for y in profile.years:
        old, new = paths.for_year(y), Paths(rs, iso3, y)
        status = load_json(old.weather / f"status_{y}.json", {})
        if old.cutout.exists() and status.get("sha256") == digest(old.cutout):
            link_missing(old.cutout, new.cutout)
            save_json(new.weather / f"status_{y}.json", {**status, "replay_link_of": str(old.cutout)})
            linked.append(y)
    save_json(
        Path(root) / iso3 / "replay.json",
        {
            "started_utc": stamp(),
            "original_out": str(settings.out),
            "decisions": [r["id"] for r in records],
            "profile_hash": profile.hash(),
        },
    )
    out = {"root": str(root), "weather_linked": linked, "decisions": [r["id"] for r in records]}
    if run:
        out["years"] = rebuild(rs, iso3, profile.years)
        out["next"] = f"cgd replay {iso3} --root {root} --compare"
    else:
        out["next"] = f"cgd replay {iso3} --root {root} --run   (then --compare)"
    return out


def rebuild(replay, iso3, years):
    """Run weather, the build stages and dispatch for each year under the replay root, here.

    Returns, per year, the last stage reached and its status; a year stops at its first
    stage that fails or is blocked.
    """
    reached = {}
    for year in years:
        steps = [
            lambda y=year: runner.run_stage(replay, iso3, y, "weather"),
            lambda y=year: runner.run_build(replay, iso3, y),
            lambda y=year: runner.run_stage(replay, iso3, y, "dispatch"),
        ]
        for name, step in zip(["weather", "build", "dispatch"], steps, strict=True):
            code, result = step()
            reached[year] = {"stage": name, "exit_code": code}
            if code:
                break
    return reached


def close(a, b, rtol=NUMERIC_RTOL):
    """Are two summary values equal, numbers within a relative tolerance?"""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= rtol * max(abs(a), abs(b), 1.0)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k], rtol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(close(x, y, rtol) for x, y in zip(a, b, strict=True))
    return a == b


def compare_stage(old, new, stage):
    """Differences between two runs of one stage (empty list: they match)."""
    a, b = runner.stage_state(old, stage), runner.stage_state(new, stage)
    if not a:
        return []
    if b.get("status") != "complete":
        return [f"{stage}: replay is {b.get('status', 'missing')}"]
    diffs = []
    ma, mb = load_json(old.stage(stage) / "manifest.json", {}), load_json(new.stage(stage) / "manifest.json", {})
    for name, entry in ma.get("outputs", {}).items():
        other = mb.get("outputs", {}).get(name)
        if other is None:
            diffs.append(f"{stage}: output {name} missing in replay")
        elif not entry["path"].endswith(".nc") and entry["sha256"] != other["sha256"]:
            diffs.append(f"{stage}: {name} differs")
    if stage == "dispatch":
        sa, sb = a["summary"], b["summary"]
        if not close(sa.get("objective"), sb.get("objective"), OBJECTIVE_RTOL):
            diffs.append(f"dispatch: objective {sa.get('objective')} vs {sb.get('objective')}")
        if abs((sa.get("final_shed_mwh") or 0) - (sb.get("final_shed_mwh") or 0)) > SHED_MWH:
            diffs.append(f"dispatch: shedding {sa.get('final_shed_mwh')} vs {sb.get('final_shed_mwh')} MWh")
    else:
        for key, value in a.get("summary", {}).items():
            if key not in IGNORE and not close(value, b.get("summary", {}).get(key)):
                diffs.append(f"{stage}: summary {key} {value} vs {b.get('summary', {}).get(key)}")
    ca = {c["id"]: c["status"] for c in a.get("checks", [])}
    cb = {c["id"]: c["status"] for c in b.get("checks", [])}
    diffs += [f"{stage}: {k} {ca[k]} vs {cb.get(k)}" for k in ca if ca[k] != cb.get(k)]
    return diffs


def compare(settings, iso3, root, years=None):
    """Compare every stage of every year between the original and the replay."""
    paths, profile, _ = runner.context(settings, iso3)
    rs = replay_settings(settings, root)
    report = {}
    for y in years or profile.years:
        diffs = []
        for stage in STAGES:
            diffs += compare_stage(paths.for_year(y), Paths(rs, iso3, y), stage)
        report[y] = diffs or "matches"
    ok = all(v == "matches" for v in report.values())
    save_json(Path(root) / iso3 / "replay_comparison.json", {"compared_utc": stamp(), "matches": ok, "years": report})
    return {"matches": ok, "years": report}
