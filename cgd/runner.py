"""Running one stage for one country-year, with everything around it.

Before: the profile is valid, every non-default value has a decision record, earlier
stages are done and none has an unanswered failure, and the anchor year is ahead where
needed. After: result.json (summary, checks, outputs) and manifest.json in the stage's
folder, the year's checks.json and manifest.json updated, and a compact JSON summary
returned for the agent. Exit code: 0 done, 2 done with open failures, 1 error/blocked.
"""

import importlib
import os
import socket
import traceback

from . import decisions, provenance
from .profile import load_profile
from .types import BUILD_STAGES, STAGES, Paths
from .util import load_json, locked, save_json, stamp

NEEDS_ANCHOR = {"grid", "network"}  # other years reuse the anchor's result of these stages


class BlockedError(RuntimeError):
    """A stage or command cannot run yet; the message says why."""


Blocked = BlockedError  # earlier name, kept for callers


def stage_state(paths, stage):
    """The stored result of a stage ({} if never run)."""
    return load_json(paths.stage(stage) / "result.json", {})


def context(settings, iso3, year=None, strict=False):
    """(paths, profile, records), after checking the profile and decision coverage."""
    paths = Paths(settings, iso3, year)
    profile = load_profile(paths.profile)
    records = decisions.load_records(paths)
    problems = [f"{r['id']}: {p}" for r in records for p in decisions.validate_record(r, profile.iso3)]
    problems += decisions.coverage(profile, records, require_approval=strict)
    if problems:
        raise BlockedError("Profile/decisions not in order: " + "; ".join(problems))
    if year is not None and year not in profile.years:
        raise BlockedError(f"{year} is not one of the profile's years {profile.years}")
    return paths, profile, records


def blockers(paths, profile, records, stage):
    """Why a stage may not run yet (empty list: it may)."""
    found = [
        f"{path} is not set: run `cgd survey {paths.iso3}`"
        for path in ("weather.box", "renewables.carriers")
        if profile.get(path) is None
    ]
    for earlier in STAGES[: STAGES.index(stage)]:
        state = stage_state(paths, earlier)
        if state.get("status") != "complete":
            found.append(f"{earlier} is not complete for {paths.year}")
            continue
        fails, _ = decisions.open_items(state.get("checks", []), paths.year, records)
        found += [f"{earlier}: {c['id']} failed and is not resolved ({c['message']})" for c in fails]
    anchor_done = stage_state(paths.for_year(profile.anchor), stage).get("status") == "complete"
    if stage in NEEDS_ANCHOR and paths.year != profile.anchor and not anchor_done:
        found.append(f"the anchor year {profile.anchor} has not completed {stage}")
    return found


def record_year(paths, stage, result_dict, manifest):
    """Merge a stage's checks and manifest into the year's checks.json and manifest.json."""
    checks = load_json(paths.year_dir / "checks.json", {})
    checks[stage] = result_dict["checks"]
    save_json(paths.year_dir / "checks.json", checks)
    manifests = load_json(paths.year_dir / "manifest.json", {})
    manifests[stage] = manifest
    save_json(paths.year_dir / "manifest.json", manifests)


def compact(stage, paths, state, records):
    """What the agent reads: summary numbers, every non-passing check, what is open."""
    checks = state.get("checks", [])
    fails, warns = decisions.open_items(checks, paths.year, records)
    return {
        "stage": stage,
        "country": paths.iso3,
        "year": paths.year,
        "status": state.get("status"),
        "error": state.get("error"),
        "summary": state.get("summary", {}),
        "checks": {c["id"]: c["status"] for c in checks},
        "not_passing": [
            {"id": c["id"], "status": c["status"], "message": c["message"], "decisions": c["decisions"]}
            for c in checks
            if c["status"] != "pass"
        ],
        "open_failures": [c["id"] for c in fails],
        "open_warnings": [c["id"] for c in warns],
    }


def run_stage(settings, iso3, year, stage, force=False, **options):
    """Run one stage; returns (exit code, compact summary)."""
    paths, profile, records = context(settings, iso3, year)
    found = blockers(paths, profile, records, stage)
    if found and not force:
        return 1, {"stage": stage, "country": paths.iso3, "year": year, "status": "blocked", "blockers": found}
    module = importlib.import_module(f"cgd.{stage}")
    folder = paths.stage(stage)
    with locked(folder / ".lock"):
        state = {
            "status": "running",
            "started_utc": stamp(),
            "host": socket.gethostname(),
            "pid": os.getpid(),
            "profile_hash": profile.hash(),
        }
        save_json(folder / "result.json", state)
        try:
            result = module.run(profile, year, paths, **options)
        except Exception as error:
            traceback.print_exc()
            state.update(status="failed", error=f"{type(error).__name__}: {error}", finished_utc=stamp())
            save_json(folder / "result.json", state)
            return 1, compact(stage, paths, state, records)
        manifest = provenance.manifest(stage, profile, records, year, result, settings)
        state.update(result.to_dict(), status="complete", finished_utc=stamp(), forced=bool(found))
        save_json(folder / "manifest.json", manifest)
        save_json(folder / "result.json", state)
        record_year(paths, stage, state, manifest)
    out = compact(stage, paths, state, records)
    return (2 if out["open_failures"] else 0), out


def run_build(settings, iso3, year, until=None, first=None):
    """Run the build stages in order (from `first`, default the first not complete) up to `until`."""
    paths, _, _ = context(settings, iso3, year)
    last = BUILD_STAGES.index(until) if until else len(BUILD_STAGES) - 1
    start = (
        BUILD_STAGES.index(first)
        if first
        else next(
            (i for i, s in enumerate(BUILD_STAGES) if stage_state(paths, s).get("status") != "complete"), last + 1
        )
    )
    outputs, code = [], 0
    for stage in BUILD_STAGES[start : last + 1]:
        code, out = run_stage(settings, iso3, year, stage)
        outputs.append(out)
        if code:
            break
    return code, {"country": iso3, "year": year, "stages": outputs}


def stale(paths, profile, stage):
    """Why a completed stage's result may be out of date (empty: current)."""
    state = stage_state(paths, stage)
    reasons = []
    if state.get("profile_hash") and state["profile_hash"] != profile.hash():
        reasons.append("profile changed since it ran")
    for earlier in STAGES[: STAGES.index(stage)]:
        before = stage_state(paths, earlier)
        if before.get("finished_utc") and state.get("finished_utc") and before["finished_utc"] > state["finished_utc"]:
            reasons.append(f"{earlier} reran after it")
            break
    return reasons
