"""`cgd doctor`: is this machine ready to build, and where is everything?

Each item is ``ok``, ``warn`` (works, but something is missing for part of the pipeline) or
``fail`` (a build cannot run), with the fix. The answer also lists where the toolkit, its
documentation and the agent skill live, so an agent installed elsewhere can find them.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from pathlib import Path

from . import __version__, sources
from .settings import TOOLKIT, Settings

DOCS = {
    name: TOOLKIT / "docs" / f"{name}.md"
    for name in [
        "getting-started",
        "configuration",
        "cli",
        "outputs",
        "decisions",
        "checks",
        "agent-playbook",
        "architecture",
        "data-sources",
        "troubleshooting",
    ]
}
SKILL = TOOLKIT / "skill" / "country-grid-data"
PACKAGES = ["pypsa", "linopy", "atlite", "geopandas", "rasterio", "xarray", "networkx", "snakemake", "yaml"]
GLOBAL_SOURCES = ["ember_yearly", "ember_monthly", "irena_statistics", "demandcast", "powerplantmatching_inputs"]


def item(name: str, status: str, detail: str, fix: str | None = None) -> dict:
    """One readiness check, with the fix when it is not ok."""
    out = {"check": name, "status": status, "detail": detail}
    if fix:
        out["fix"] = fix
    return out


def check_folder(name: str, path: Path, min_free_gb: float) -> dict:
    """A folder that must exist (or be creatable) and be writable, with enough free space."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    if not os.access(probe, os.W_OK):
        return item(name, "fail", f"{path} is not writable", f"set `{name}` in the site file or CGD_{name.upper()}")
    free = shutil.disk_usage(probe).free / 1e9
    status = "ok" if free >= min_free_gb else "warn"
    return item(name, status, f"{path} ({free:,.0f} GB free)", None if status == "ok" else f"needs ~{min_free_gb:g} GB")


def check_pypsa_earth(settings: Settings) -> list[dict]:
    """The pinned, unmodified PyPSA-Earth clone and its environment."""
    from .pypsa_earth import check_checkout, pinned_commit

    fix = f"./get_pypsa_earth.sh {settings.pypsa_earth}"
    try:
        head = check_checkout(settings.pypsa_earth)
        found = [item("pypsa_earth", "ok", f"{settings.pypsa_earth} at {head[:10]} (pinned)")]
    except RuntimeError as error:
        found = [item("pypsa_earth", "fail", str(error), fix)]
    python = settings.python
    found.append(
        item("environment", "ok", str(python))
        if python.exists()
        else item("environment", "fail", f"no interpreter at {python}", f"{fix} (without --no-env)")
    )
    if not (settings.pypsa_earth / "data" / "hydrobasins").exists():
        found.append(item("data_bundle", "warn", "PyPSA-Earth's data bundle is not downloaded", fix))
    found[0]["pinned_commit"] = pinned_commit()[1]
    return found


def check_packages() -> list[dict]:
    """Packages the stages need, in the interpreter running this command."""
    missing = [p for p in PACKAGES if importlib.util.find_spec(p) is None]
    if missing:
        return [
            item(
                "packages",
                "fail",
                f"missing in {sys.executable}: {', '.join(missing)}",
                "run cgd with PyPSA-Earth's interpreter: $CGD_PYPSA_EARTH/.pixi/envs/default/bin/python -m cgd",
            )
        ]
    return [item("packages", "ok", f"{sys.executable}")]


def check_solvers() -> dict:
    """At least one LP solver is installed."""
    found = [name for name in ("gurobipy", "highspy") if importlib.util.find_spec(name)]
    if not found:
        return item("solvers", "fail", "neither gurobipy nor highspy is installed", "pip install highspy")
    note = "" if "gurobipy" in found else " (no Gurobi: choose HiGHS through decision D-DS-04)"
    return item("solvers", "ok", ", ".join(found) + note)


def check_sources() -> dict:
    """Every global source is pinned."""
    missing = [s for s in GLOBAL_SOURCES if sources.current(s) is None]
    if missing:
        fixes = "; ".join(f"cgd sources fetch {s}" for s in missing)
        return item("sources", "warn", f"not pinned yet: {', '.join(missing)}", fixes)
    return item("sources", "ok", "every global source is pinned")


def run(settings: Settings) -> dict:
    """Every readiness check, plus where things are."""
    checks = [
        item("toolkit", "ok", f"cgd {__version__} at {TOOLKIT}"),
        item("settings", "ok", f"from {settings.source}"),
        check_folder("out", settings.out, 200),
        check_folder("snapshots", settings.snapshots, 20),
        check_folder("countries", settings.countries, 0),
        *check_pypsa_earth(settings),
        *check_packages(),
        check_solvers(),
        check_sources(),
    ]
    if not (TOOLKIT / "docs" / "decisions.md").exists():
        checks.append(
            item(
                "install",
                "fail",
                "docs/decisions.md is not next to the package",
                "run cgd from a clone of the toolkit (pip install -e .), not from a wheel",
            )
        )
    return {
        "ready": not any(c["status"] == "fail" for c in checks),
        "checks": checks,
        "paths": {
            "toolkit": str(TOOLKIT),
            "skill": str(SKILL),
            "docs": {k: str(v) for k, v in DOCS.items()},
            "out": str(settings.out),
            "countries": str(settings.countries),
            "pypsa_earth": str(settings.pypsa_earth),
        },
    }
