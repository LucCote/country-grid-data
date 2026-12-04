"""Stage `assemble`: the year's final network, published with its tables.

Applies the network-wide options that are not part of PyPSA-Earth: net imports or exports (D-GR-07),
plant outages as a derating by carrier (D-PL-07), a cap on pumped storage (D-PL-06),
biomass availability set to Ember's bioenergy generation (D-PL-09) and monthly market fuel and
carbon prices (D-DS-05, cgd/costs.py).
Then checks the network's structure (an error stops here: the network is unusable) and
the fleet against peak demand (C-PL-04, C-PL-05), and publishes
<out>/<ISO3>/<year>/network_pypsa_earth.nc with the plant list, demand and settings.
"""

import shutil
from pathlib import Path

from . import checks, costs
from .checks.plants import check_firm_margin, check_pumped_storage
from .references import FIRM, References
from .types import StageResult
from .util import hours_of, save_json


def add_net_imports(n, twh, buses):
    """Ember's annual net imports as a flat, fixed flow at the import buses (equal split)."""
    if not twh:
        return {"net_imports_twh": twh or 0.0}
    mw = abs(twh) * 1e6 / len(n.snapshots) / len(buses)
    if "imports" not in n.carriers.index:
        n.add("Carrier", "imports", co2_emissions=0.0)
    for bus in buses:
        if bus not in n.buses.index:
            raise ValueError(f"import bus {bus} is not in the network")
        if twh > 0:
            n.add(
                "Generator",
                f"{bus} net imports",
                bus=bus,
                carrier="imports",
                p_nom=mw,
                p_min_pu=1.0,
                p_max_pu=1.0,
                marginal_cost=0.0,
            )
        else:
            n.add("Load", f"{bus} net exports", bus=bus, carrier="exports", p_set=mw)
    return {"net_imports_twh": twh, "mw_per_bus": round(mw, 1), "buses": list(buses)}


def add_net_trade_by_demand(n, twh):
    """Ember's annual net imports (or, if negative, exports) as a flat injection (withdrawal) spread
    over every bus in proportion to its demand (D-GR-07 `ember_net_trade_by_demand`).

    For trade that crosses many borders (France's exports go to five neighbours) one entry bus would
    pile several GW on one node. Flat and price-blind, like `ember_net_imports`."""

    if not twh:
        return {"net_imports_twh": twh or 0.0}
    weights = n.snapshot_weightings.generators
    energy = n.get_switchable_as_dense("Load", "p_set").mul(weights, axis=0).sum().groupby(n.loads.bus).sum()
    energy = energy[energy > 0]
    mw = abs(twh) * 1e6 / float(weights.sum()) * energy / energy.sum()
    carrier = "imports" if twh > 0 else "exports"
    if carrier not in n.carriers.index:
        n.add("Carrier", carrier, co2_emissions=0.0)
    for bus, size in mw.items():
        if twh > 0:
            n.add(
                "Generator",
                f"{bus} net imports",
                bus=bus,
                carrier="imports",
                p_nom=float(size),
                p_min_pu=1.0,
                p_max_pu=1.0,
                marginal_cost=0.0,
            )
        else:
            n.add("Load", f"{bus} net exports", bus=bus, carrier="exports", p_set=float(size))
    return {"net_imports_twh": twh, "flat_mw": round(float(mw.sum()), 1), "buses": len(mw)}


def derate(n, rates):
    """Multiply each carrier's availability by (1 - forced-outage rate) (D-PL-07)."""
    done = {}
    for carrier, rate in rates.items():
        for static, series in [(n.generators, n.generators_t), (n.storage_units, n.storage_units_t)]:
            names = static.index[static.carrier == carrier]
            varying = names.intersection(series.p_max_pu.columns)
            series.p_max_pu[varying] *= 1 - rate
            static.loc[names.difference(varying), "p_max_pu"] *= 1 - rate
            if len(names):
                done[carrier] = rate
    return done


def cap_pumped_storage(n, reference_gw):
    """Scale pumped storage down to the reference capacity (D-PL-06); never up."""
    phs = n.storage_units.index[n.storage_units.carrier == "PHS"]
    model_gw = float(n.storage_units.p_nom[phs].sum()) / 1e3
    factor = min(1.0, reference_gw / model_gw) if model_gw else 1.0
    n.storage_units.loc[phs, "p_nom"] *= factor
    return {"model_gw": round(model_gw, 2), "reference_gw": reference_gw, "factor": round(factor, 3)}


def cap_bioenergy(n, target_twh):
    """Constant availability for the biomass plants so available energy equals `target_twh` (at most 100%) (D-PL-09).

    With 2020 fuel costs biomass is the cheapest fuel plant, so without this it runs flat out
    (India and Brazil 2.4-2.7x Ember) and displaces the thermal plants that set the margin."""
    gens = n.generators.index[n.generators.carrier == "biomass"]
    mw = float(n.generators.p_nom[gens].sum())
    if not len(gens) or not mw or not target_twh:
        return {"note": "no biomass plants or no reference generation"}
    hours = float(n.snapshot_weightings.generators.sum())
    cf = min(1.0, target_twh * 1e6 / (mw * hours))
    n.generators.loc[gens, "p_max_pu"] = cf
    varying = gens.intersection(n.generators_t.p_max_pu.columns)
    if len(varying):
        n.generators_t.p_max_pu[varying] = n.generators_t.p_max_pu[varying].clip(upper=cf)
    return {
        "gw": round(mw / 1e3, 2),
        "target_twh": round(target_twh, 2),
        "availability": round(cf, 4),
        "short_twh": round(max(0.0, target_twh - mw * hours / 1e6), 2),
    }


def structure_problems(n, iso2, year):
    """Structural faults that make a network unusable (each is a sentence)."""
    import numpy as np

    demand = n.get_switchable_as_dense("Load", "p_set").sum(axis=1)
    problems = [
        (not n.snapshots.equals(hours_of(year)), "not every hour of the year"),
        (n.buses.empty or n.generators.empty or n.loads.empty or n.lines.empty, "missing buses, plants, load or lines"),
        ("country" in n.buses and not set(n.buses.country.dropna()) <= {iso2}, "buses outside the country"),
        (not np.isfinite(demand).all() or (demand <= 0).any(), "missing or non-positive demand"),
        (n.generators.p_nom_extendable.any() or n.lines.s_nom_extendable.any(), "unexpected expansion"),
    ]
    return [text for failed, text in problems if failed]


def firm_capacity_gw(n):
    """Thermal, nuclear, bio and geothermal capacity at its availability, plus reservoir hydro and pumped storage."""
    g = n.generators[n.generators.carrier.isin(FIRM)]
    thermal = float((g.p_nom * g.p_max_pu).sum())
    storage = float(n.storage_units.p_nom[n.storage_units.carrier.isin(["hydro", "PHS"])].sum())
    return (thermal + storage) / 1e3


def apply_options(n, profile, refs, year, costs_csv=None):
    """The network-wide options, in order; returns what each did."""
    record = {}
    if profile.get("grid.cross_border") == "ember_net_imports":
        record["imports"] = add_net_imports(n, refs.net_imports_twh(year), profile.get("grid.import_buses"))
    elif profile.get("grid.cross_border") == "ember_net_trade_by_demand":
        record["imports"] = add_net_trade_by_demand(n, refs.net_imports_twh(year))
    if profile.get("plants.outages") == "derate_by_fuel":
        record["derated"] = derate(n, profile.get("plants.forced_outage_rates"))
    if profile.get("plants.bioenergy_availability") == "ember_generation":
        record["bioenergy"] = cap_bioenergy(n, refs.generation(year).get("Bioenergy"))
    if profile.get("plants.pumped_storage") == "cap_to_reference":
        found = refs.national("pumped_storage_gw", year)
        if found is None:
            raise ValueError(f"No pumped_storage_gw for {year} in national_statistics (D-PL-06)")
        record["pumped_storage"] = cap_pumped_storage(n, found[0])
    if profile.get("dispatch.fuel_prices") == "market_monthly":
        if costs_csv is None or not Path(costs_csv).exists():
            raise ValueError(f"technology-data costs not found at {costs_csv} (D-DS-05)")
        record["market_costs"] = costs.set_market_costs(
            n,
            costs.pinned_prices(year),
            costs.read_costs(costs_csv),
            carbon=profile.get("dispatch.carbon_price") == "eu_ets_monthly",
        )
    elif profile.get("dispatch.carbon_price") != "none":
        raise ValueError("dispatch.carbon_price needs dispatch.fuel_prices: market_monthly (D-DS-05)")
    return record


def publish(paths, n, profile):
    """Write the network and copy its tables next to it; returns the outputs."""
    nodes = profile.get("grid.nodes")
    paths.year_dir.mkdir(parents=True, exist_ok=True)
    out = {"network": paths.year_dir / "network_pypsa_earth.nc"}
    n.export_to_netcdf(out["network"])
    for src, name in [
        (paths.resources / "powerplants.csv", "powerplants.csv"),
        (paths.resources / "powerplants_raw.csv", "powerplants_raw.csv"),
        (paths.resources / "demand_profiles.csv", "demand_profiles.csv"),
        (paths.work / "run_configs" / f"{paths.name}.yaml", "pypsa_earth_config.yaml"),
        (paths.resources / f"bus_regions/busmap_elec_s_{nodes}.csv", f"busmap_elec_s_{nodes}.csv"),
    ]:
        if src.exists():
            shutil.copy2(src, paths.year_dir / name)
            out[name] = paths.year_dir / name
    return out


def run(profile, year, paths):
    """Run the assemble stage for one year (see the module docstring)."""
    import pypsa

    refs = References(profile.iso3)
    n = pypsa.Network(paths.stage_network("hydro"))
    record = apply_options(
        n, profile, refs, year, costs_csv=paths.resources / f"costs_{profile.get('dispatch.cost_year')}.csv"
    )
    problems = structure_problems(n, profile.iso2, year)
    if problems:
        raise ValueError("The network is unusable: " + "; ".join(problems))
    n.consistency_check()
    demand = n.get_switchable_as_dense("Load", "p_set").sum(axis=1)
    peak_gw, firm_gw = float(demand.max()) / 1e3, firm_capacity_gw(n)
    phs_gw = float(n.storage_units.p_nom[n.storage_units.carrier == "PHS"].sum()) / 1e3
    phs_ref = refs.national("pumped_storage_gw", year)
    results = [
        check_pumped_storage(phs_gw, phs_ref and phs_ref[0], checks.limits(profile, "C-PL-04")),
        check_firm_margin(firm_gw, peak_gw, checks.limits(profile, "C-PL-05")),
    ]
    outputs = publish(paths, n, profile)
    save_json(paths.stage("assemble") / "options.json", record)
    summary = {
        "buses": len(n.buses),
        "lines": len(n.lines),
        "links": len(n.links),
        "annual_demand_twh": round(float(demand.sum()) / 1e6, 1),
        "peak_demand_gw": round(peak_gw, 1),
        "firm_capacity_gw": round(firm_gw, 1),
        "pumped_storage_gw": round(phs_gw, 2),
        "capacity_gw": (n.generators.groupby("carrier").p_nom.sum() / 1e3).round(2).to_dict(),
        "storage_gw": (n.storage_units.groupby("carrier").p_nom.sum() / 1e3).round(2).to_dict(),
        "options": record,
    }
    used = dict(refs.used)
    if "market_costs" in record:
        from . import sources

        used.update({s: sources.current(s)["files"][0]["sha256"] for s in costs.SOURCES})
    return StageResult(
        outputs=outputs,
        summary=summary,
        checks=results,
        provenance={"inputs": {"network": paths.stage_network("hydro")}, "sources": used},
    )
