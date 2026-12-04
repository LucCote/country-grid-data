"""Running PyPSA-Earth: a private workspace per country-year, its config, and Snakemake.

PyPSA-Earth itself is an unmodified clone of the commit in pypsa_earth.pin, fetched from
GitHub by get_pypsa_earth.sh; a checkout at another commit or with local changes is refused.
Each workspace gets its own copy of that code, links to its read-only data bundle, and links
to the pinned snapshots of every input, so PyPSA-Earth reads exactly the registered files and
downloads nothing that has a snapshot.
"""

import os
import subprocess
import sys
from pathlib import Path

from . import references, sources
from .settings import TOOLKIT
from .util import compute_budget, copy_missing, digest, hours_of, link_missing, write_if_changed

RESOLUTION = 0.3  # weather grid, degrees (as in ncar_era5.py)
SHARED_DATA = {
    "GDP",
    "copernicus",
    "gebco",
    "hydrobasins",
    "landcover",
    "natura",
    "demand",
    "ssp2-2.6",
    "eia860m",
    "eez",
}
PIN = TOOLKIT / "pypsa_earth.pin"
# sources PyPSA-Earth reads from its workspace; linked from their snapshots
PINNED_LOCAL = ["irena_statistics", "demandcast", "powerplantmatching_inputs", "technology_data"]
PINNED_WORKSPACE = ["gadm", "worldpop", "osm"]


def pinned_commit():
    """(repository URL, commit) from pypsa_earth.pin."""
    values = dict(
        line.split("=", 1) for line in PIN.read_text().splitlines() if line.startswith("PYPSA_EARTH_") and "=" in line
    )
    return values["PYPSA_EARTH_REPO"].strip(), values["PYPSA_EARTH_COMMIT"].strip()


def check_checkout(source):
    """Refuse a PyPSA-Earth checkout that is not the pinned commit, unmodified."""
    _, commit = pinned_commit()
    fix = f"run country_grid_data/get_pypsa_earth.sh {source}"
    try:
        head = subprocess.run(
            ["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        changed = subprocess.run(
            ["git", "-C", str(source), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(f"{source} is not a PyPSA-Earth git checkout; {fix}") from error
    if head != commit:
        raise RuntimeError(f"{source} is at {head[:10]}, not the pinned {commit[:10]} (pypsa_earth.pin); {fix}")
    if changed:
        raise RuntimeError(
            f"{source} has local changes ({changed.splitlines()[0]} ...); the toolkit runs an "
            f"unmodified PyPSA-Earth: {fix} into a clean folder"
        )
    return head


def setup_workspace(source, work):
    """A private PyPSA-Earth run folder: its own copy of the pinned code, shared read-only data."""
    check_checkout(source)
    for name in ["Snakefile", "config.default.yaml", "configs", "scripts"]:
        copy_missing(source / name, work / name)
    for item in (source / "data").iterdir():
        if item.name in SHARED_DATA:
            link_missing(item, work / "data" / item.name)
        elif item.is_file():
            copy_missing(item, work / "data" / item.name)
    os.environ["XDG_DATA_HOME"] = str(work / ".local/share")  # powerplantmatching reads its data here
    os.environ["XDG_CACHE_HOME"] = str(work / ".cache")
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]


def place(stored, sha, target, work):
    """Make `target` hold the pinned bytes: link it if absent, check it if present.

    A private copy that differs is replaced by a link; a file inside a folder shared with
    the checkout (a symlinked folder) is never written to, so a mismatch there stops the build.
    """
    target = Path(target)
    if target.is_symlink() and Path(os.readlink(target)) == Path(stored):
        return "linked"
    if target.exists():
        if digest(target) == sha:
            return "verified"
        shared = [d for d in target.parents if d.is_symlink() and work in d.parents]
        if shared:
            raise sources.SourceError(
                f"{target} differs from its pinned snapshot and sits in {shared[0]}, a folder "
                "shared with the PyPSA-Earth checkout; restore the pinned file or update the snapshot"
            )
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(stored)
    return "linked"


def pin_inputs(paths, profile, lock=None):
    """Make the workspace read every pinned snapshot; returns {source: [sha256] or a count}."""
    context = {"name": paths.name, "cost_year": profile.get("dispatch.cost_year")}
    pinned = {}
    for source in PINNED_LOCAL:
        spec = sources.spec(source)
        key = sources.key_for(source, profile.iso3, context["cost_year"] if source == "technology_data" else None)
        rel = Path(sources.expand(spec["workspace_path"], paths.settings, **context))
        entry = sources.current(source, key, lock)
        if entry is None:
            continue
        single = len(entry["files"]) == 1 and entry["files"][0]["name"] == rel.name
        root = paths.work / (rel.parent if single else rel)
        for f in entry["files"]:
            place(f["stored"], f["sha256"], root / f["name"], paths.work)
        pinned[source] = (
            [f["sha256"] for f in entry["files"]] if len(entry["files"]) < 5 else f"{len(entry['files'])} files"
        )
    for source in PINNED_WORKSPACE:
        entry = sources.current(source, profile.iso3, lock)
        if entry is None:
            continue
        for f in entry["files"]:
            place(f["stored"], f["sha256"], paths.work / f["name"], paths.work)
        pinned[source] = [f["sha256"] for f in entry["files"]]
    return pinned


def missing_snapshots(profile, lock=None):
    """Required sources without a snapshot, with the command that fetches each."""
    need = [
        ("ember_yearly", "global"),
        ("ember_monthly", "global"),
        ("irena_statistics", "global"),
        ("demandcast", "global"),
        ("powerplantmatching_inputs", "global"),
        ("technology_data", str(profile.get("dispatch.cost_year"))),
    ]
    return [
        f"cgd sources fetch {s}" + (f" --key {k}" if k != "global" else "")
        for s, k in need
        if sources.current(s, k, lock) is None
    ]


def archive_inputs(paths, profile, stage, lock=None):
    """After a stage, pin what PyPSA-Earth downloaded during it (OSM, GADM, WorldPop) if not yet pinned."""
    archived = {}
    for source in PINNED_WORKSPACE:
        spec = sources.spec(source)
        if spec.get("after_stage") != stage or sources.current(source, profile.iso3, lock):
            continue
        try:
            sources.fetch(
                paths.settings,
                source,
                profile.iso3,
                workspace=paths.work,
                lock=lock,
                context={"name": paths.name, "iso3": profile.iso3, "iso3_lower": profile.iso3.lower()},
            )
            archived[source] = "archived"
        except sources.SourceError as error:
            archived[source] = f"not archived: {error}"
    return archived


def isolated_options(profile, refs, year):
    """PyPSA-Earth's simplify options for small isolated grids (D-GR-03)."""
    share = profile.get("grid.merge_isolated_below_load_share")
    choice = profile.get("grid.isolated_grids")
    if choice == "merge":
        return {
            "p_threshold_drop_isolated": False,
            "p_threshold_merge_isolated": False,
            "s_threshold_fetch_isolated": share,
        }
    if choice == "keep":
        return {
            "p_threshold_drop_isolated": False,
            "p_threshold_merge_isolated": False,
            "s_threshold_fetch_isolated": False,
        }
    demand = refs.demand_twh(year) or refs.demand_twh(year - 1)  # drop: share -> mean MW
    return {
        "p_threshold_drop_isolated": round(share * demand * 1e6 / 8760, 1),
        "p_threshold_merge_isolated": False,
        "s_threshold_fetch_isolated": False,
    }


def write_config(profile, paths, refs, demand_only=False, custom_busmap=False):
    """The PyPSA-Earth settings for this country-year (a YAML file in the workspace).

    demand_only: for years after the demand source ends, demand is built for its last
    year and relabelled (D-DM-04).
    """
    import yaml

    year, last_demand = paths.year, references.demand_last_year()
    calendar_year = last_demand if demand_only else year
    cutout = f"{profile.iso3}-{year}-era5"
    box = profile.get("weather.box")
    irena_gen = profile.get("hydro.irena_normalization_year") or min(year, references.irena_generation_last_year())
    hydro_normalization = {"method": "irena", "year": irena_gen}
    plants_filter = f"(DateIn <= {year} or DateIn != DateIn) and (DateOut >= {year} or DateOut != DateOut)"
    if profile.get("plants.status_filter"):
        plants_filter += f" and ({profile.get('plants.status_filter')})"
    hydro = {"normalization": hydro_normalization}
    if profile.get("hydro.reservoir_hours"):
        hydro["hydro_max_hours_default"] = float(profile.get("hydro.reservoir_hours"))
    osm_pinned = sources.current("osm", profile.iso3) is not None
    config = {
        "run": {"name": paths.name, "shared_cutouts": True},
        "countries": [profile.iso2],
        "scenario": {"clusters": [profile.get("grid.nodes")], "opts": [""], "ll": ["copt"], "simpl": [""]},
        "build_shape_options": {"gadm_layer_id": int(profile.get("demand.gadm_level"))},
        "snapshots": {"start": f"{calendar_year}-01-01", "end": f"{calendar_year + 1}-01-01", "inclusive": "left"},
        "enable": {
            "retrieve_databundle": False,
            "retrieve_cost_data": True,
            "download_osm_data": not osm_pinned,
            "build_cutout": False,
            "retrieve_cutout": False,
            "progress_bar": False,
            "custom_busmap": bool(custom_busmap),
        },
        "atlite": {
            "default": cutout,
            "nprocesses": 2,
            "cutouts": {
                cutout: {
                    "module": "era5",
                    "x": box["x"],
                    "y": box["y"],
                    "dx": RESOLUTION,
                    "dy": RESOLUTION,
                    "time": [str(year), str(year)],
                }
            },
        },
        "electricity": {
            "extendable_carriers": {k: [] for k in ["Generator", "StorageUnit", "Store", "Link"]},
            "powerplants_filter": plants_filter,
            "renewable_carriers": profile.get("renewables.carriers"),
            "custom_powerplants": {"method": False, "filepaths": []},
            "estimate_renewable_capacities": {
                "stats": "irena",
                "year": min(year, references.irena_capacity_last_year()),
            },
        },
        "lines": {"s_max_pu": profile.get("grid.line_s_max_pu")},
        "load_options": {"source": "demcast", "weather_year": min(year, last_demand), "scale": 1.0},
        "osm": {"build_osm_network": {"split_overpassing_lines": True, "overpassing_lines_tolerance": 100}},
        "clustering": {"simplify_network": isolated_options(profile, refs, year)},
        "renewable": {"hydro": hydro},
        "co2": {"automatic_emission": {"enable": True}, "emission_price": 0.0},
        "costs": {"year": int(profile.get("dispatch.cost_year")), "technology_data_version": "v0.13.2"},
        "solving": {"options": {"load_shedding": 100, "noisy_costs": False}, "solver": {"name": "highs"}},
    }
    path = paths.work / "run_configs" / (f"{paths.name}_demand_skeleton.yaml" if demand_only else f"{paths.name}.yaml")
    write_if_changed(path, yaml.safe_dump(config, sort_keys=False))
    return path


def workflow(work, config, targets, profile):
    """Run PyPSA-Earth's Snakemake workflow up to the given output files.

    Snakemake gets the profile's build budget (cores, memory), capped by this machine, so
    parallel rules stay within the memory available.
    """
    cores, memory_gb, _ = compute_budget(profile, "build")
    cmd = [
        sys.executable,
        "-m",
        "snakemake",
        "--cores",
        str(cores),
        "--rerun-incomplete",
        "--rerun-triggers",
        "mtime",
        "--nolock",
        "--configfile",
        str(config),
        "--printshellcmds",
    ]
    if memory_gb != float("inf"):
        cmd += ["--resources", f"mem_mb={int(memory_gb * 1000 * 0.85)}"]
    print("WORKFLOW", " ".join(cmd + ["--", *targets]), flush=True)
    subprocess.run(cmd + ["--", *targets], cwd=work, check=True)


def set_calendar(network_path, year):
    """Give a year-independent network (the anchor's base grid) this year's hours."""
    import pypsa

    n = pypsa.Network(network_path)
    if not n.snapshots.equals(hours_of(year)):
        n.set_snapshots(hours_of(year))
        n.snapshot_weightings.loc[:, :] = 1.0
        n.export_to_netcdf(network_path)
