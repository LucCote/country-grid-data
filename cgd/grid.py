"""Stage `grid`: today's OpenStreetMap grid via PyPSA-Earth (D-GR-04, D-GR-05).

The anchor year builds the base network and bus regions; every other year copies them,
so nodes and line names are the same in all years. This module also holds the grid
transformations the `network` stage applies: the HVDC converter merge (D-GR-02), the reuse
of the anchor's clustering, and connectivity summaries.
"""

from . import pypsa_earth
from .references import References
from .sources import SourceError
from .types import StageResult
from .util import copy_missing, haversine_km, link_missing

ANCHOR_ENTRIES = [
    "osm",
    "shapes",
    "base_network",
    "natura.tiff",
    "bus_regions/regions_onshore.geojson",
    "bus_regions/regions_offshore.geojson",
]


def prepare(profile, paths):
    """Workspace, pinned inputs and the weather link: what every PyPSA-Earth stage needs first."""
    missing = pypsa_earth.missing_snapshots(profile)
    if missing:
        raise SourceError("Inputs are not pinned yet; run: " + "; ".join(missing))
    if not paths.cutout.exists():
        raise FileNotFoundError(f"No weather for {paths.name}: run the weather stage ({paths.cutout})")
    pypsa_earth.setup_workspace(paths.settings.pypsa_earth, paths.work)
    pinned = pypsa_earth.pin_inputs(paths, profile)
    link_missing(paths.cutout, paths.work / "cutouts" / paths.cutout.name)
    return pinned


def copy_anchor_grid(paths, anchor):
    """Copy the anchor year's grid (year-independent) into this year's workspace."""
    a = paths.for_year(anchor)
    if not (a.networks / "base.nc").exists():
        raise FileNotFoundError(f"The anchor year {anchor} has no grid yet; run its grid stage first")
    for entry in ANCHOR_ENTRIES:
        if (a.resources / entry).exists():
            copy_missing(a.resources / entry, paths.resources / entry)
    for name in ["gadm", "WorldPop"]:
        if (a.work / "data" / name).exists():
            link_missing(a.work / "data" / name, paths.work / "data" / name)
    copy_missing(a.networks / "base.nc", paths.networks / "base.nc")
    pypsa_earth.set_calendar(paths.networks / "base.nc", paths.year)  # the grid is reusable; its calendar is not


def grid_summary(n):
    """Size of a network's grid: buses, lines, links, DC buses, GW-km."""
    lines_gw_km = float((n.lines.s_nom * n.lines.length).sum()) / 1e3
    links_gw_km = float((n.links.p_nom * n.links.length).sum()) / 1e3 if "length" in n.links else 0.0
    return {
        "buses": len(n.buses),
        "ac_buses": int((n.buses.carrier == "AC").sum()),
        "dc_buses": int((n.buses.carrier == "DC").sum()),
        "lines": len(n.lines),
        "links": len(n.links),
        "lines_gw_km": round(lines_gw_km, 1),
        "links_gw_km": round(links_gw_km, 1),
        "voltages_kv": sorted({float(v) for v in n.buses.v_nom.dropna().unique()})[:12],
    }


def connected_parts(n):
    """Connected parts of the grid (lines and links), each with its mean load and generation capacity."""
    import networkx as nx

    graph = nx.Graph()
    graph.add_nodes_from(n.buses.index)
    graph.add_edges_from(zip(n.lines.bus0, n.lines.bus1, strict=True))
    graph.add_edges_from(zip(n.links.bus0, n.links.bus1, strict=True))
    load = n.get_switchable_as_dense("Load", "p_set").mean().groupby(n.loads.bus).sum() if len(n.loads) else None
    gen = n.generators.groupby("bus").p_nom.sum().add(n.storage_units.groupby("bus").p_nom.sum(), fill_value=0)
    parts = []
    for part in nx.connected_components(graph):
        buses = list(part)
        parts.append(
            {
                "buses": len(buses),
                "load_mw": float(load.reindex(buses).fillna(0).sum()) if load is not None else 0.0,
                "gen_mw": float(gen.reindex(buses).fillna(0).sum()),
            }
        )
    return sorted(parts, key=lambda p: -p["buses"])


def merge_converter_buses(work, name):
    """Merge each HVDC converter bus into the AC bus its converter connects to (D-GR-02).

    PyPSA-Earth keeps converter stations as separate DC buses, so clustering gives each one
    a node (China: 171 of 200) and they collect load. Afterwards HVDC lines are links between
    AC buses. Edits the simplified network, its regions and busmap; does nothing once done.
    """
    import pypsa

    path = work / "networks" / name / "elec_s.nc"
    n = pypsa.Network(path)
    dc = n.buses.index[n.buses.carrier == "DC"]
    if not len(dc):
        return None
    to_ac = converter_targets(n, dc)
    moved_mw = move_dc_loads(n, dc, to_ac)
    for component in ["Generator", "StorageUnit", "Store"]:
        frame = n.df(component)
        frame["bus"] = frame["bus"].replace(to_ac)
    for component in ["Line", "Link", "Transformer"]:
        frame = n.df(component)
        frame["bus0"], frame["bus1"] = frame.bus0.replace(to_ac), frame.bus1.replace(to_ac)
        n.mremove(component, frame.index[frame.bus0 == frame.bus1])  # converters become self-loops
    n.mremove("Bus", dc)
    n.export_to_netcdf(path)
    remap_regions(work / "resources" / name / "bus_regions", to_ac)
    return {"dc_buses_merged": len(dc), "mean_load_moved_mw": round(moved_mw, 1)}


def converter_targets(n, dc):
    """{DC bus: AC bus}: the AC end of its converter link, else the nearest AC bus."""
    import numpy as np

    ac = n.buses.index.difference(dc)
    to_ac = {}
    for b0, b1 in zip(n.links.bus0, n.links.bus1, strict=True):
        if b0 in dc and b1 in ac:
            to_ac.setdefault(b0, b1)
        elif b1 in dc and b0 in ac:
            to_ac.setdefault(b1, b0)
    for bus in dc.difference(list(to_ac)):
        km = haversine_km(n.buses.x[bus], n.buses.y[bus], n.buses.x[ac].to_numpy(), n.buses.y[ac].to_numpy())
        to_ac[bus] = ac[int(np.argmin(km))]
    return to_ac


def move_dc_loads(n, dc, to_ac):
    """Add each DC bus's load to its AC bus; returns the mean MW moved."""
    p_set = n.get_switchable_as_dense("Load", "p_set")
    moved_mw = float(p_set[n.loads.index[n.loads.bus.isin(dc)]].mean().sum())
    for load_name in n.loads.index[n.loads.bus.isin(dc)]:
        target = to_ac[n.loads.at[load_name, "bus"]]
        host = n.loads.index[n.loads.bus == target]
        if len(host):
            n.loads_t.p_set[host[0]] = p_set[host[0]] + p_set[load_name]
            n.remove("Load", load_name)
        else:
            n.loads.at[load_name, "bus"] = target
    return moved_mw


def remap_regions(regions, to_ac):
    """Point the simplified network's regions and busmap at the AC buses."""
    import geopandas as gpd
    import pandas as pd

    for file in [regions / "regions_onshore_elec_s.geojson", regions / "regions_offshore_elec_s.geojson"]:
        shapes = gpd.read_file(file) if file.exists() else None
        if shapes is not None and shapes["name"].astype(str).isin(to_ac).any():
            shapes["name"] = shapes["name"].astype(str).replace(to_ac)
            shapes = shapes.dissolve(by="name", aggfunc="first").reset_index()
            file.unlink()
            shapes.to_file(file, driver="GeoJSON")
    busmap = pd.read_csv(regions / "busmap_elec_s.csv", index_col=0)
    busmap.iloc[:, 0] = busmap.iloc[:, 0].astype(str).replace(to_ac)
    busmap.to_csv(regions / "busmap_elec_s.csv")


def same_buses(network, busmap_csv):
    """Does this simplified network have exactly the buses the anchor's busmap clusters?"""
    import pandas as pd
    import pypsa

    return set(pypsa.Network(network).buses.index.astype(str)) == set(
        pd.read_csv(busmap_csv, index_col=0).index.astype(str)
    )


def run(profile, year, paths):
    """Run the grid stage for one year: build (anchor year) or copy the base grid."""
    import pypsa

    from .weather import coverage_check

    pinned = prepare(profile, paths)
    archived = {}
    if year == profile.anchor:
        config = pypsa_earth.write_config(profile, paths, References(profile.iso3))
        regions = [f"resources/{paths.name}/bus_regions/regions_{s}.geojson" for s in ("onshore", "offshore")]
        pypsa_earth.workflow(paths.work, config, [f"networks/{paths.name}/base.nc", *regions], profile)
        archived = pypsa_earth.archive_inputs(paths, profile, "grid")
    else:
        copy_anchor_grid(paths, profile.anchor)
    n = pypsa.Network(paths.networks / "base.nc")
    summary = {
        **grid_summary(n),
        "anchor_year": profile.anchor,
        "built_here": year == profile.anchor,
        "connected_parts": len(connected_parts(n)),
        "archived_sources": archived,
    }
    results = []
    coverage = coverage_check(
        profile,
        [
            paths.resources / "bus_regions/regions_onshore.geojson",
            paths.resources / "bus_regions/regions_offshore.geojson",
        ],
    )
    if coverage:
        results.append(coverage)
    return StageResult(
        outputs={"base_network": paths.networks / "base.nc"},
        summary=summary,
        checks=results,
        provenance={"inputs": {"cutout": paths.cutout}, "sources": pinned, "osm_from_snapshot": "osm" in pinned},
    )


def anchor_gw_km(paths, anchor):
    """The anchor year's line GW-km after clustering (from its network stage), or None."""
    from .util import load_json

    result = load_json(paths.for_year(anchor).stage("network") / "result.json", {})
    return result.get("summary", {}).get("lines_gw_km")
