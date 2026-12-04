"""`cgd survey`: the country's scale before any PyPSA-Earth run (playbook step 1).

Ember capacity, generation and demand by year; registered peaks; area and population;
OSM substations and HVDC lines when an OSM snapshot exists. Computes the country-dependent
defaults (weather box, renewable carriers) into the profile's `derived:` section and sizes
the compute budget; suggests a node count, which stays a decision (D-GR-01).
"""

import math

from . import sources
from .references import References
from .util import save_json

BASE_CARRIERS = ["solar", "onwind", "hydro"]
OFFSHORE = ["offwind-ac", "offwind-dc"]


def ember_table(refs, years):
    """Per year: capacity and generation by category, demand and net imports."""
    rows = {}
    for y in years:
        cap, used = refs.capacity(y)
        rows[y] = {
            "capacity_gw": {k: round(v, 2) for k, v in cap.items()},
            "capacity_year": used,
            "generation_twh": {k: round(v, 1) for k, v in refs.generation(y).items()},
            "demand_twh": refs.demand_twh(y),
            "net_imports_twh": refs.net_imports_twh(y),
            "peak_gw_registered": (refs.national("peak_demand_gw", y) or [None])[0],
        }
    return rows


def offshore_wind_mw(iso3):
    """IRENA's latest offshore wind capacity for the country (MW), or None if IRENA is not pinned."""
    import pandas as pd

    try:
        path = sources.path_of("irena_statistics", verify=False)
    except sources.SourceError:
        return None
    table = pd.read_excel(
        path, sheet_name="Country", usecols=["ISO3 code", "Technology", "Year", "Electricity Installed Capacity (MW)"]
    )
    rows = table[(table["ISO3 code"] == iso3) & table.Technology.astype(str).str.contains("Offshore", case=False)]
    return float(rows.groupby("Year")["Electricity Installed Capacity (MW)"].sum().iloc[-1]) if len(rows) else 0.0


def shape_facts(settings, iso3, fetch):
    """Bounds, area (km2) of the country from GADM level 0, fetching GADM if allowed."""
    import geopandas as gpd

    key = iso3
    if sources.current("gadm", key) is None:
        if not fetch:
            return None
        sources.fetch(settings, "gadm", key, context={"iso3": iso3})
    ((_, path),) = sources.files_of("gadm", key)
    shape = gpd.read_file(path, layer="ADM_0")
    return {
        "bounds": [round(float(b), 3) for b in shape.total_bounds],
        "area_km2": round(float(shape.to_crs(6933).area.sum()) / 1e6),
    }


def osm_facts(iso3):
    """Substations and HVDC lines in the pinned OSM extract (None before the first grid stage)."""
    import geopandas as gpd

    if sources.current("osm", iso3) is None:
        return None
    files = dict(sources.files_of("osm", iso3))
    subs = next((p for n, p in files.items() if n.endswith("all_raw_substations.geojson")), None)
    cables = next((p for n, p in files.items() if n.endswith("all_raw_cables.geojson")), None)
    lines = next((p for n, p in files.items() if n.endswith("all_raw_lines.geojson")), None)
    facts = {"substations": len(gpd.read_file(subs)) if subs else None}
    if lines:
        frame = gpd.read_file(lines)
        facts["lines"] = len(frame)
        facts["hvdc_lines"] = int(frame.get("frequency", gpd.GeoSeries()).astype(str).eq("0").sum())
    if cables:
        facts["cables"] = len(gpd.read_file(cables))
    return facts


def weather_box(bounds):
    """Country bounds + 1 degree, rounded outward to whole degrees (D-WX-01 default)."""
    x0, y0, x1, y1 = bounds
    return {
        "x": [max(-180, math.floor(x0 - 1)), min(180, math.ceil(x1 + 1))],
        "y": [max(-90, math.floor(y0 - 1)), min(90, math.ceil(y1 + 1))],
    }


def size(demand_twh, nodes):
    """Compute budget from the country's scale (China at 200 nodes built in 96 GB; its dispatch
    ran out of memory at 96 GB)."""
    big = (demand_twh or 0) > 3000 or nodes == "all" or nodes >= 150
    return {
        "build": {"cpus": 8, "mem": "96G" if big else "64G", "time": "12:00:00"},
        "dispatch": {"cpus": 8, "mem": "160G" if big else "48G", "time": "12:00:00"},
    }


def suggest_nodes(demand_twh):
    """A starting point for D-GR-01; large grids lose meaning at 50 nodes (C-GR-03)."""
    d = demand_twh or 0
    return 50 if d < 2500 else 100 if d < 5000 else 200


def run(settings, profile, paths, fetch=True):
    """Survey the country; returns (facts, profile with derived defaults and resources)."""
    refs = References(profile.iso3)
    table = ember_table(refs, profile.years)
    shape = shape_facts(settings, profile.iso3, fetch)
    offshore = offshore_wind_mw(profile.iso3)
    latest = table[profile.years[-1]]
    derived = dict(profile.data.get("derived") or {})
    if shape:
        derived["weather.box"] = weather_box(shape["bounds"])
    derived["renewables.carriers"] = BASE_CARRIERS[:2] + (OFFSHORE if offshore else []) + BASE_CARRIERS[2:]
    profile.data["derived"] = derived
    profile.data["resources"] = size(latest["demand_twh"], profile.get("grid.nodes"))
    facts = {
        "country": profile.iso3,
        "ember": table,
        "shape": shape,
        "osm": osm_facts(profile.iso3),
        "offshore_wind_mw_irena": offshore,
        "derived": derived,
        "resources": profile.data["resources"],
        "suggested_nodes": suggest_nodes(latest["demand_twh"]),
        "nodes_in_profile": profile.get("grid.nodes"),
        "attention": attention(table, profile.years, offshore),
    }
    save_json(paths.reference / "survey.json", facts)
    return facts, profile


def attention(table, years, offshore):
    """What is likely to need a decision, from the survey numbers."""
    notes, last = [], table[years[-1]]
    gen, total = last["generation_twh"], sum(last["generation_twh"].values()) or 1
    if gen.get("Hydro", 0) / total > 0.25:
        notes.append(
            f"large hydro ({gen['Hydro'] / total:.0%} of generation): hydro scaling and storage (D-HY-01, D-HY-03)"
        )
    if offshore:
        notes.append(f"offshore wind ({offshore:,.0f} MW): weather box must cover the EEZ sites (D-WX-01, D-RE-03)")
    imports = last.get("net_imports_twh") or 0
    if last.get("demand_twh") and abs(imports) / last["demand_twh"] > 0.05:
        notes.append(f"net imports {imports:+.1f} TWh ({imports / last['demand_twh']:+.0%} of demand): D-GR-07")
    if last["capacity_gw"].get("Other fossil", 0) > 0.15 * sum(last["capacity_gw"].values()):
        notes.append("large 'other fossil' fleet: check fuel labels and captive plants (D-PL-03, D-PL-05)")
    if not any(t["peak_gw_registered"] for t in table.values()):
        notes.append("no registered national peak: C-DM-02 will ask for one (national_statistics.csv)")
    return notes
