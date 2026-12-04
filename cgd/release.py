"""`cgd release`: freeze a country's data package, once a human has approved it.

Refuses unless: every decision record is approved; every stage of every year is complete
and current; no check is left unanswered; the report is newer than the last stage; and
citation.yaml is filled in. The package (networks, tables, checks, manifests, report,
profile and records, source lock, SHA256SUMS) goes to <out>/<ISO3>/release/<version>/,
ready to deposit (e.g. Zenodo). Shapes from GADM are never included (its licence forbids
redistribution); node loads derived from them are.
"""

import shutil

from . import decisions, runner
from .sources import LOCK
from .types import STAGES
from .util import digest, save_json, stamp

YEAR_FILES = [
    "network_pypsa_earth.nc",
    "powerplants.csv",
    "demand_profiles.csv",
    "pypsa_earth_config.yaml",
    "checks.json",
    "manifest.json",
    "dispatch/dispatch_solved.nc",
    "dispatch/network_dispatch.nc",
    "dispatch/line_adjustments.csv",
    "dispatch/dispatch_status.json",
]


def problems(paths, profile, records):
    """Everything standing between this country and a release (empty: ready)."""
    found = [f"{r['id']} is not approved" for r in records if not decisions.approved(r)]
    last_finish = ""
    for y in profile.years:
        yp = paths.for_year(y)
        for stage in STAGES:
            state = runner.stage_state(yp, stage)
            if state.get("status") != "complete":
                found.append(f"{y} {stage} is {state.get('status', 'not run')}")
                continue
            last_finish = max(last_finish, state["finished_utc"])
            found += [f"{y} {stage}: {r}" for r in runner.stale(yp, profile, stage)]
            fails, warns = decisions.open_items(state.get("checks", []), y, records)
            found += [f"{y} {c['id']} ({c['status']}) is not answered" for c in fails + warns]
    methods = paths.report / "methods.md"
    if not methods.exists() or (last_finish and stamp_of(methods) < last_finish):
        found.append("the report is missing or older than the last stage run (cgd report)")
    citation = paths.country / "citation.yaml"
    if not citation.exists() or "TO FILL IN" in citation.read_text():
        found.append("countries/<ISO3>/citation.yaml is not filled in")
    return found


def stamp_of(path):
    """A file's modification time as UTC ISO text."""
    from datetime import datetime, timezone

    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")


def run(settings, iso3, version, approved_by):
    """Freeze the release package; returns (exit code, summary)."""
    paths, profile, records = runner.context(settings, iso3, strict=True)
    found = problems(paths, profile, records)
    if found:
        return 1, {"released": False, "problems": found}
    target = paths.out / "release" / version
    if target.exists():
        return 1, {"released": False, "problems": [f"{target} exists; releases are never overwritten"]}
    for y in profile.years:
        for name in YEAR_FILES:
            src = paths.for_year(y).year_dir / name
            if src.exists():
                (target / str(y) / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target / str(y) / name)
    shutil.copytree(paths.report, target / "report")
    shutil.copytree(paths.country, target / "country", ignore=shutil.ignore_patterns("superseded", "*.lock"))
    shutil.copy2(LOCK, target / "sources_lock.json")
    files = sorted(p for p in target.rglob("*") if p.is_file())
    (target / "SHA256SUMS").write_text("".join(f"{digest(p)}  {p.relative_to(target)}\n" for p in files))
    save_json(
        target / "release.json",
        {
            "country": iso3,
            "version": version,
            "approved_by": approved_by,
            "released_utc": stamp(),
            "profile_hash": profile.hash(),
            "decisions": [r["id"] for r in records],
            "files": len(files),
        },
    )
    return 0, {
        "released": True,
        "path": str(target),
        "files": len(files),
        "next": "deposit the folder (e.g. Zenodo) and put the DOI in citation.yaml",
    }
