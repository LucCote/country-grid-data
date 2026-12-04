"""Stage `plants`: the year's plant list, corrected before PyPSA-Earth uses it (D-PL-01..05).

powerplantmatching's list is kept as powerplants_raw.csv; the cleaned list is rebuilt from
it on every run and rewritten only when it changes (so Snakemake does not rerun). Steps:
  1. bio fuel types relabelled as Bioenergy, which PyPSA-Earth keeps (D-PL-02);
  2. a thermal plant whose name states its fuel gets that fuel (D-PL-03);
  3. a plant only in old databases within `duplicate_km` of a GEM plant of the same fuel
     is a duplicate (D-PL-04);
  4. each fuel's total is scaled to the reference capacity, up to `max_scale_up` (D-PL-05);
  5. plants whose commissioning year powerplantmatching made up are flagged in `DateIn_imputed` (D-PL-08).

powerplantmatching fills a missing `DateIn` with the mean of the plant's (country, fuel) group,
after PyPSA-Earth's in-service query has let the undated plant through. Such a plant is in every
year's list with a date that is neither its own nor stable between years (India's 2020 list holds
50 GW of solar dated 2017.356, Khavda among it). PyPSA-Earth needs a date to build the network, so
the date stays; anything that uses vintages (a build margin) must treat flagged plants as undated.
"""

import ast

from . import checks, pypsa_earth
from .checks.plants import check_capacity_by_fuel, check_imputed_dates, check_old_only
from .references import FUEL_GROUP, References
from .types import StageResult
from .util import digest, haversine_km, keep_raw, replace_if_changed, save_json

# powerplantmatching's bio fuel types are not carriers PyPSA-Earth knows, so it silently drops them.
BIO = {"Solid Biomass": "Bioenergy", "Biogas": "Bioenergy", "Waste": "Bioenergy"}
# A thermal plant whose name states its fuel gets that fuel (GEO labels "Vindhyachal Stps Coal India" as Oil).
NAME_FUEL = [
    ("lignite", "Lignite"),
    ("coal", "Hard Coal"),
    ("nuclear", "Nuclear"),
    ("atomic", "Nuclear"),
    ("ccgt", "CCGT"),
    ("combined cycle", "CCGT"),
    (" gas", "CCGT"),
]
THERMAL = {"Hard Coal", "Lignite", "CCGT", "OCGT", "Natural Gas", "Oil", "Nuclear"}
OLD_DATABASES = {"GEO", "GPD", "CARMA"}  # superseded by the GEM trackers


def databases(project_ids):
    """The set of source databases in a projectID cell ("{'GEM': [...], 'GEO': [...]}")."""
    try:
        return set(ast.literal_eval(project_ids))
    except (ValueError, SyntaxError, TypeError):
        return set()


def old_only(plants):
    """Mask: plants whose only sources are old databases."""
    return plants.projectID.map(lambda ids: bool(databases(ids)) and databases(ids) <= OLD_DATABASES)


def fuel_from_name(plants):
    """Relabel thermal plants whose name contradicts their fuel group; returns what changed."""
    import numpy as np

    relabelled = []
    for i, row in plants[plants.Fueltype.isin(THERMAL)].iterrows():
        fuel = next((f for word, f in NAME_FUEL if word in f" {str(row.Name).lower()} "), None)
        if fuel and FUEL_GROUP[fuel] != FUEL_GROUP[row.Fueltype]:
            relabelled.append(
                {"name": row.Name, "mw": float(np.nan_to_num(row.Capacity)), "was": row.Fueltype, "now": fuel}
            )
            plants.at[i, "Fueltype"] = fuel
    return relabelled


def find_duplicates(plants, km_limit):
    """Old-database-only plants within km_limit of a GEM (non-old) plant of the same fuel group."""
    import numpy as np

    only_old = old_only(plants)
    group = plants.Fueltype.map(FUEL_GROUP)
    duplicates, drop = [], []
    for g in group.dropna().unique():
        gem = plants[(group == g) & ~only_old]
        for i, row in plants[(group == g) & only_old].iterrows():
            km = haversine_km(row.lon, row.lat, gem.lon.to_numpy(), gem.lat.to_numpy())
            if len(gem) and np.isfinite(km).any() and np.nanmin(km) <= km_limit:
                drop.append(i)
                duplicates.append(
                    {
                        "name": row.Name,
                        "mw": float(np.nan_to_num(row.Capacity)),
                        "same_as": gem.Name.iloc[int(np.nanargmin(km))],
                    }
                )
    return drop, duplicates


def imputed_dates(plants, min_plants=5):
    """Mask: plants whose DateIn powerplantmatching filled in with its group mean (D-PL-08).

    The filled value is a non-integer year shared by every undated plant of one fuel (the
    mean of the dated ones), so a non-integer DateIn shared by at least `min_plants` plants of
    the same fuel type is taken as filled in. Real fractional dates (a merge of two sources)
    are rarely shared that widely.
    """
    import numpy as np
    import pandas as pd

    if "DateIn" not in plants:
        return pd.Series(False, index=plants.index)
    date = pd.to_numeric(plants.DateIn, errors="coerce").round(6)
    fractional = (date - np.floor(date)).abs() > 1e-6
    shared = date[fractional].groupby([plants.Fueltype[fractional], date[fractional]]).transform("size")
    return pd.Series(shared.reindex(plants.index).fillna(0).to_numpy() >= min_plants, index=plants.index)


def imputed_by_group(plants):
    """By Ember category (solar and wind included): GW with a filled-in commissioning year, total GW;
    and the filled-in values by fuel type."""
    group = plants.Fueltype.map({**FUEL_GROUP, "Solar": "Solar", "Wind": "Wind"})
    flag = plants.DateIn_imputed.astype(bool)
    total = (plants.groupby(group).Capacity.sum() / 1e3).round(2).to_dict()
    gw = (plants[flag].groupby(group[flag]).Capacity.sum() / 1e3).round(2).to_dict()
    values = (
        {
            f: sorted(round(float(v), 3) for v in d.unique())
            for f, d in plants.DateIn[flag].groupby(plants.Fueltype[flag])
        }
        if "DateIn" in plants
        else {}
    )
    return gw, total, values


def pumped(plants):
    """Mask: pumped-storage plants."""
    return plants.Technology.astype(str).str.contains("Pumped", case=False)


def by_group(plants):
    """GW by Ember category (hydro without pumped storage)."""
    group = plants.Fueltype.map(FUEL_GROUP)
    rows = ~((group == "Hydro") & pumped(plants))
    return (plants[rows].groupby(group[rows]).Capacity.sum() / 1e3).to_dict()


def old_only_by_group(plants):
    """GW only in old databases, by Ember category."""
    group = plants.Fueltype.map(FUEL_GROUP)
    mask = old_only(plants)
    return (plants[mask].groupby(group[mask]).Capacity.sum() / 1e3).to_dict()


def scale_to(plants, reference, max_up):
    """Scale each fuel group's total to the reference GW (hydro without pumped storage)."""
    group = plants.Fueltype.map(FUEL_GROUP)
    is_pumped = pumped(plants)
    scaling = {}
    for g in sorted(set(FUEL_GROUP.values())):
        rows = (group == g) & ~is_pumped if g == "Hydro" else (group == g)
        model_gw = float(plants.loc[rows, "Capacity"].sum()) / 1e3
        if g not in reference or model_gw <= 0:
            continue
        factor = min(reference[g] / model_gw, max_up)
        plants.loc[rows, "Capacity"] *= factor
        scaling[g] = {
            "model_gw": round(model_gw, 2),
            "ember_gw": round(reference[g], 2),
            "factor": round(factor, 3),
            "missing_gw": round(reference[g] - model_gw * factor, 2),
        }
    return scaling


def reference_capacity(profile, refs, year):
    """{Ember category: GW} that fleet totals are scaled to (D-PL-05), and where it came from."""
    choice = profile.get("plants.totals_reference")
    if choice == "none":
        return None, "none"
    ember, ember_year = refs.capacity(year)
    if choice == "ember":
        return ember, f"Ember {ember_year}"
    national = {g: refs.national(f"capacity_gw:{g}", year) for g in set(FUEL_GROUP.values())}
    return {g: v[0] for g, v in national.items() if v}, "national statistics"


def clean(plants, profile, reference):
    """Apply the four steps to a plant DataFrame (edited in place); returns the record."""
    if profile.get("plants.relabel_bio"):
        plants["Fueltype"] = plants.Fueltype.replace(BIO)
    relabelled = fuel_from_name(plants) if profile.get("plants.fuel_from_name") else []
    duplicates, drop = [], []
    if profile.get("plants.duplicate_km") > 0:
        drop, duplicates = find_duplicates(plants, profile.get("plants.duplicate_km"))
    plants.drop(drop, inplace=True)
    plants["DateIn_imputed"] = imputed_dates(plants, profile.get("plants.imputed_date_min_plants"))
    imputed_gw, listed_gw, imputed_values = imputed_by_group(plants)
    before = by_group(plants)
    scaling = scale_to(plants, reference, profile.get("plants.max_scale_up")) if reference else {}
    return {
        "relabelled": relabelled,
        "duplicates_dropped": duplicates,
        "duplicates_dropped_gw": round(sum(d["mw"] for d in duplicates) / 1e3, 2),
        "gw_before_scaling": {k: round(v, 2) for k, v in before.items()},
        "ember_scaling": scaling,
        "gw_after": {k: round(v, 2) for k, v in by_group(plants).items()},
        "imputed_dates_gw": imputed_gw,
        "listed_gw_incl_solar_wind": listed_gw,
        "imputed_date_values": imputed_values,
    }


def run(profile, year, paths):
    """Run the plants stage for one year (see the module docstring)."""
    import pandas as pd

    refs = References(profile.iso3)
    config = pypsa_earth.write_config(profile, paths, refs)
    pypsa_earth.workflow(paths.work, config, [f"resources/{paths.name}/powerplants.csv"], profile)
    csv, record_path = paths.resources / "powerplants.csv", paths.stage("plants") / "plant_cleanup.json"
    raw = keep_raw(csv, record_path, "powerplants_raw.csv")
    plants = pd.read_csv(raw, index_col=0)
    reference, reference_name = reference_capacity(profile, refs, year)
    record = clean(plants, profile, reference)
    tmp = csv.with_suffix(".tmp")
    plants.to_csv(tmp)
    replace_if_changed(tmp, csv)
    ember, ember_year = refs.capacity(year)
    record.update(reference=reference_name, ember_year=ember_year, output_sha256=digest(csv))
    save_json(record_path, record)

    model = {g: v for g, v in record["gw_before_scaling"].items() if g in set(FUEL_GROUP.values())}
    ember_conv = {g: v for g, v in ember.items() if g in set(FUEL_GROUP.values())}
    results = [
        check_capacity_by_fuel(model, ember_conv, checks.limits(profile, "C-PL-01")),
        check_old_only(old_only_by_group(plants), by_group(plants), checks.limits(profile, "C-PL-02")),
        check_imputed_dates(
            record["imputed_dates_gw"], record["listed_gw_incl_solar_wind"], checks.limits(profile, "C-PL-06")
        ),
    ]
    largest = sorted(record["relabelled"] + record["duplicates_dropped"], key=lambda r: -r["mw"])[:5]
    summary = {
        "plants": len(plants),
        "relabelled": len(record["relabelled"]),
        "duplicates_dropped": len(record["duplicates_dropped"]),
        "duplicates_dropped_gw": record["duplicates_dropped_gw"],
        "gw_before_scaling": record["gw_before_scaling"],
        "scale_factors": {g: s["factor"] for g, s in record["ember_scaling"].items()},
        "missing_gw": {g: s["missing_gw"] for g, s in record["ember_scaling"].items() if abs(s["missing_gw"]) > 0.5},
        "imputed_dates_gw": record["imputed_dates_gw"],
        "ember_year": ember_year,
        "largest_changes": [{"name": r["name"], "mw": round(r["mw"])} for r in largest],
    }
    return StageResult(
        outputs={"powerplants": csv, "powerplants_raw": raw, "plant_cleanup": record_path},
        summary=summary,
        checks=results,
        provenance={"sources": dict(refs.used)},
    )
