"""Stage `network`: PyPSA-Earth's simplified and clustered network for the year.

Runs PyPSA-Earth up to the simplified network, merges HVDC converter buses (D-GR-02),
reuses the anchor year's clustering when the grid is the same (D-GR-04), then clusters to
`grid.nodes` (D-GR-01). This is where the grid meets demand and plants, so the checks of
connectivity, node count, load placement and lost plants run here.
"""

import functools
import shutil

from . import checks, pypsa_earth
from .checks.demand import check_node_population
from .checks.grid import check_backbone_nodes, check_connected_parts, check_dc_buses, check_grid_vs_anchor
from .checks.plants import check_capacity_lost
from .grid import anchor_gw_km, connected_parts, grid_summary, merge_converter_buses, same_buses
from .references import CARRIER_GROUP, FUEL_GROUP, References
from .types import StageResult
from .util import save_json

CONVENTIONAL = sorted(set(FUEL_GROUP.values()))  # groups that come from the plant list


def population_by_region(regions, tif, max_px=2000):
    """People inside each region, from a WorldPop raster.

    Large regions are read on a coarser grid by GDAL's sum resampling, which keeps totals
    (a 100 m raster over western China would not fit in memory at full resolution).
    """
    import numpy as np
    import rasterio
    from affine import Affine
    from rasterio.enums import Resampling
    from rasterio.features import geometry_mask
    from rasterio.warp import reproject
    from rasterio.windows import Window, WindowError, from_bounds

    people = {}
    with rasterio.open(tif) as src:
        regions = regions.to_crs(src.crs)
        for name, geom in zip(regions["name"].astype(str), regions.geometry, strict=True):
            try:
                win = from_bounds(*geom.bounds, transform=src.transform).round_offsets().round_lengths()
                win = win.intersection(Window(0, 0, src.width, src.height))
            except WindowError:
                people[name] = 0.0
                continue
            f = max(1, int(np.ceil(max(win.width, win.height) / max_px)))
            shape = (max(1, int(np.ceil(win.height / f))), max(1, int(np.ceil(win.width / f))))
            transform = src.window_transform(win) * Affine.scale(f, f)
            data = np.zeros(shape, dtype="float64")
            reproject(
                rasterio.band(src, 1),
                data,
                src_transform=src.transform,
                src_crs=src.crs,
                src_nodata=src.nodata,
                dst_transform=transform,
                dst_crs=src.crs,
                dst_nodata=0.0,
                resampling=Resampling.sum,
            )
            inside = geometry_mask([geom], out_shape=shape, transform=transform, invert=True)
            people[name] = float(np.clip(data[inside], 0, None).sum())
    return people


def load_and_population_shares(n, regions_file, tif):
    """({node: share of annual load}, {node: share of population}) for C-DM-03."""
    import geopandas as gpd

    load = n.get_switchable_as_dense("Load", "p_set").sum().groupby(n.loads.bus).sum()
    load_share = (load / load.sum()).to_dict()
    people = population_by_region(gpd.read_file(regions_file), tif)
    total = sum(people.values())
    return load_share, ({k: v / total for k, v in people.items()} if total else {})


def network_capacity_by_group(n):
    """GW in the network by Ember category (generators and hydro storage, pumped storage excluded)."""
    gens = n.generators.groupby(n.generators.carrier.map(CARRIER_GROUP)).p_nom.sum()
    hydro = n.storage_units.p_nom[n.storage_units.carrier == "hydro"].sum()
    gens["Hydro"] = gens.get("Hydro", 0.0) + hydro
    return {g: float(v) / 1e3 for g, v in gens.items() if g in CONVENTIONAL}


def bus_counts(path):
    """(AC buses, DC buses) in a network file, read without loading the network (it can be several GB)."""
    import xarray as xr

    with xr.open_dataset(path) as ds:
        carriers = ds["buses_carrier"].values if "buses_carrier" in ds else []
        dc = int((carriers == "DC").sum()) if len(carriers) else 0
        total = ds.sizes.get("buses_i", len(carriers))
    return int(total) - dc, dc


def dc_buses(path):
    """DC buses in a network file, read without loading the network."""
    return bus_counts(path)[1]


def build(profile, paths):
    """Run PyPSA-Earth to the clustered network; returns (clustered path, merge record, clustering note)."""
    refs = References(profile.iso3)
    nodes = profile.get("grid.nodes")
    config = pypsa_earth.write_config(profile, paths, refs)
    # Renewable profiles are named explicitly: Snakemake does not rebuild a deleted intermediate
    # file on its own while the files after it still exist.
    profiles = [f"resources/{paths.name}/renewable_profiles/profile_{c}.nc" for c in profile.get("renewables.carriers")]
    pypsa_earth.workflow(paths.work, config, profiles + [f"networks/{paths.name}/elec_s.nc"], profile)
    merged = merge_converter_buses(paths.work, paths.name) if profile.get("grid.merge_converter_buses") else None
    clustering = "own clustering (anchor year)"
    if paths.year != profile.anchor:
        busmap = paths.for_year(profile.anchor).resources / "bus_regions" / f"busmap_elec_s_{nodes}.csv"
        if not busmap.exists():
            raise FileNotFoundError(f"The anchor year's clustering is missing ({busmap}); run its network stage first")
        if same_buses(paths.networks / "elec_s.nc", busmap):
            shutil.copy2(busmap, paths.work / f"data/custom_busmap_elec_s_{nodes}.csv")
            config = pypsa_earth.write_config(profile, paths, refs, custom_busmap=True)
            clustering = f"clustering of {profile.anchor} (same nodes and lines)"
        else:
            clustering = f"own clustering: the grid differs from {profile.anchor}'s"
    built = f"networks/{paths.name}/elec_s_{nodes}_ec.nc"
    pypsa_earth.workflow(paths.work, config, [built], profile)
    return paths.work / built, merged, clustering


def run(profile, year, paths):
    """Run the network stage for one year (see the module docstring)."""
    import pandas as pd
    import pypsa

    from .weather import coverage_check

    built, merged, clustering = build(profile, paths)
    out = paths.stage_network("network")
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, out)  # the workspace copy stays as built
    if merged:
        save_json(paths.stage("network") / "converter_merge.json", merged)
    n = pypsa.Network(out)
    nodes = profile.get("grid.nodes")
    ac_simplified, dc_simplified = bus_counts(paths.networks / "elec_s.nc")
    requested = ac_simplified if nodes == "all" else nodes  # full resolution: every simplified AC bus
    summary = {
        **grid_summary(n),
        "clustering": clustering,
        "converter_merge": merged,
        "dc_buses_before_clustering": dc_simplified,
        "requested_nodes": requested,
    }
    regions = paths.resources / "bus_regions" / f"regions_onshore_elec_s_{nodes}.geojson"
    tif = paths.work / "data/WorldPop" / f"{profile.iso3.lower()}_ppp_2020_UNadj_constrained.tif"
    plants = pd.read_csv(paths.resources / "powerplants.csv", index_col=0)
    from .plants import by_group

    lim = functools.partial(checks.limits, profile)
    results = [
        check_connected_parts(connected_parts(n), lim("C-GR-01")),
        check_dc_buses(summary["dc_buses_before_clustering"], lim("C-GR-02")),
        check_backbone_nodes(summary["ac_buses"], requested, lim("C-GR-03")),
        check_grid_vs_anchor(
            summary["lines_gw_km"],
            None if year == profile.anchor else anchor_gw_km(paths, profile.anchor),
            lim("C-GR-04"),
        ),
        check_capacity_lost(by_group(plants), network_capacity_by_group(n), lim("C-PL-03")),
    ]
    if regions.exists() and tif.exists():
        results.append(check_node_population(*load_and_population_shares(n, regions, tif), lim("C-DM-03")))
    else:
        from .checks import no_reference

        results.append(no_reference("C-DM-03", None, "Node load vs population (WorldPop or regions missing)"))
    coverage = coverage_check(profile, [regions, regions.with_name(regions.name.replace("onshore", "offshore"))])
    if coverage:
        results.append(coverage)
    return StageResult(
        outputs={"network": out, "regions_onshore": regions},
        summary=summary,
        checks=results,
        provenance={
            "inputs": {
                "powerplants": paths.resources / "powerplants.csv",
                "demand_profiles": paths.resources / "demand_profiles.csv",
                "cutout": paths.cutout,
            },
            "clustering": clustering,
        },
    )
