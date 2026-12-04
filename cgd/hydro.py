"""Stage `hydro`: monthly hydro energy (D-HY-01..03).

Hydro energy is reservoir inflow plus run-of-river availability (pumped storage, which
Ember does not count as hydro, is left alone). By default each month is scaled to Ember's
hydro generation for that month: the weather year decides where the water arrives and
how it varies within the month; the reference decides how much. PyPSA-Earth's own
scaling to IRENA (D-HY-02) gives the magnitudes this starts from. Run-of-river cannot
exceed 100% availability, so some energy may be clipped (C-HY-03).

Placement (D-HY-04, default `within_turbine_capacity`): PyPSA-Earth shares a basin's runoff
among its reservoirs, so some units get many times what their turbines can pass (India 2020:
a 98 MW unit given 21.7 TWh) and the dispatch spills it (C-DS-06: 25-50% of inflow in India,
China and Brazil). Month by month, each reservoir keeps at most `hydro.turbine_share` of the
water its turbines could pass; the excess and the clipped run-of-river energy go to reservoirs
with room that month, following their own hourly shape. The month's total is unchanged.
"""

import functools

import numpy as np

from . import checks
from .checks.hydro import check_hydro_annual, check_hydro_monthly_positive, check_ror_clipped
from .references import References
from .types import StageResult


def hydro_parts(n):
    """(reservoir names, run-of-river names, hourly inflow MW, hourly run-of-river p.u.)."""
    reservoirs = n.storage_units.index[n.storage_units.carrier == "hydro"]
    ror = n.generators.index[n.generators.carrier == "ror"]
    inflow = n.storage_units_t.inflow.reindex(index=n.snapshots, columns=reservoirs).fillna(0)
    ror_pu = n.get_switchable_as_dense("Generator", "p_max_pu")[ror]
    return reservoirs, ror, inflow, ror_pu


def monthly_twh(n):
    """Hydro energy per month (Series 1..12, TWh): what reservoir inflow can generate (inflow x
    efficiency_dispatch; scaling raw inflow left reservoirs ~10% short of the target) plus
    run-of-river availability."""
    reservoirs, ror, inflow, ror_pu = hydro_parts(n)
    eff = n.storage_units.efficiency_dispatch.reindex(reservoirs).replace(0, 1.0)
    hourly = inflow.mul(eff, axis=1).sum(axis=1) + ror_pu.mul(n.generators.p_nom[ror]).sum(axis=1)
    return (hourly.groupby(n.snapshots.month).sum() / 1e6).reindex(range(1, 13)).fillna(0.0)


TURBINE_SHARE = 0.9


def place_inflow(inflow, p_nom, efficiency, extra_mwh, share=TURBINE_SHARE):
    """Keep each reservoir's inflow within what its turbines can pass, month by month (D-HY-04).

    Each month a unit keeps at most `share` x p_nom x hours / efficiency; the excess, plus
    `extra_mwh` (per month: energy with nowhere else to go, e.g. clipped run-of-river), goes to
    units with room that month in proportion to their room, following each receiver's own hourly
    shape (the national shape if it has none). What no unit has room for stays where it was
    (the clipped run-of-river part is lost, as before). Same algorithm as country_network.place_inflow.

    inflow: hours x units (MW); p_nom, efficiency: per unit. Returns (new inflow, record).
    """
    out = inflow.copy()
    months = inflow.index.month
    record = {"moved_twh": 0.0, "added_twh": 0.0, "unplaced_twh": 0.0, "units_capped": set(), "by_month": {}}
    for m in range(1, 13):
        rows = months == m
        block = inflow[rows]
        hours = int(rows.sum())
        if not hours:
            continue
        cap = p_nom * hours / efficiency * share
        total = block.sum()
        over = total > cap
        excess = float((total - cap)[over].sum())
        kept = block.copy()
        kept.loc[:, over] = block.loc[:, over] * (cap[over] / total[over]).to_numpy()
        pool = excess + float(extra_mwh.get(m, 0.0))
        room = (cap - kept.sum()).clip(lower=0)
        room[over] = 0.0
        placed = min(pool, float(room.sum()))
        if placed > 0:
            add = room / room.sum() * placed
            shape = kept.div(kept.sum().replace(0, np.nan), axis=1)
            national = block.sum(axis=1) / max(float(block.to_numpy().sum()), 1e-9)
            shape = shape.apply(lambda col, fill=national: col if col.notna().all() else fill)
            kept = kept + shape.mul(add, axis=1)
        unplaced = pool - placed
        if unplaced > 1e-6 and excess > 0:
            back = min(unplaced, excess)
            kept.loc[:, over] = kept.loc[:, over] + block.loc[:, over].mul(back / excess)
        out[rows] = kept
        record["moved_twh"] += min(excess, placed) / 1e6
        record["added_twh"] += max(placed - excess, 0.0) / 1e6
        record["unplaced_twh"] += unplaced / 1e6
        record["units_capped"] |= set(over[over].index)
        record["by_month"][m] = {
            "excess_twh": round(excess / 1e6, 3),
            "placed_twh": round(placed / 1e6, 3),
            "unplaced_twh": round(unplaced / 1e6, 3),
        }
    record["units_capped"] = len(record["units_capped"])
    for k in ("moved_twh", "added_twh", "unplaced_twh"):
        record[k] = round(record[k], 3)
    return out, record


def scale_monthly(n, target_twh, place=True, share=TURBINE_SHARE):
    """Scale each month's inflow and run-of-river availability to the target; with `place`, keep
    each reservoir's inflow within its turbines' capacity (place_inflow). Returns a record."""
    reservoirs, ror, inflow, ror_pu = hydro_parts(n)
    model = monthly_twh(n)
    factor = (target_twh / model).reindex(range(1, 13))
    if not np.isfinite(factor).all() or (factor <= 0).any():
        raise ValueError(f"cannot scale hydro: model {model.round(2).to_dict()} TWh")
    month = n.snapshots.month
    hourly = factor.reindex(month).to_numpy()[:, None]
    scaled = ror_pu * hourly
    clipped_hourly = (scaled - scaled.clip(upper=1.0)).mul(n.generators.p_nom[ror])
    scaled_inflow = inflow * hourly
    placement = None
    if place and len(reservoirs):
        su = n.storage_units.loc[reservoirs]
        eff = su.efficiency_dispatch.replace(0, 1.0)
        scaled_inflow, placement = place_inflow(
            scaled_inflow,
            su.p_nom,
            eff,
            (clipped_hourly.sum(axis=1).groupby(month).sum() / float(eff.mean())).to_dict(),
            share,
        )
    n.storage_units_t["inflow"] = n.storage_units_t.inflow.drop(columns=reservoirs, errors="ignore").join(scaled_inflow)
    n.generators_t.p_max_pu[ror] = scaled.clip(upper=1.0)
    clipped = float(clipped_hourly.sum().sum()) / 1e6
    ror_twh = float((scaled * n.generators.p_nom[ror]).sum().sum()) / 1e6
    return {
        "monthly_factor": factor.round(3).tolist(),
        "run_of_river_clipped_twh": round(clipped, 2),
        "run_of_river_twh": round(ror_twh, 2),
        "inflow_placement": placement,
    }


def target(profile, refs, year):
    """Monthly TWh the hydro energy is scaled to (D-HY-01), or None for IRENA annual (no scaling)."""
    choice = profile.get("hydro.energy_reference")
    if choice == "irena_annual":
        return None, "IRENA annual (PyPSA-Earth)"
    if choice == "national_monthly":
        series = refs.national_monthly("hydro_energy_twh", year)
        if series is None:
            raise ValueError(f"national_statistics lacks 12 months of hydro_energy_twh for {year}")
        return series, "national monthly"
    series = refs.hydro_monthly_twh(year)
    if series is None:
        raise ValueError(f"Ember lacks 12 months of {year} hydro generation for {profile.iso3}")
    return series, "Ember monthly"


def run(profile, year, paths):
    """Run the hydro stage for one year (see the module docstring)."""
    import pypsa

    refs = References(profile.iso3)
    n = pypsa.Network(paths.stage_network("renewables"))
    before = monthly_twh(n)
    ember_twh = refs.generation(year).get("Hydro")
    lim = functools.partial(checks.limits, profile)
    results = [
        check_hydro_monthly_positive(before.tolist(), lim("C-HY-01")),
        check_hydro_annual(float(before.sum()), ember_twh, lim("C-HY-02")),
    ]
    goal, name = target(profile, refs, year)
    record = {}
    if goal is not None and results[0].status == "pass":
        record = scale_monthly(
            n,
            goal,
            place=profile.get("hydro.inflow_placement") == "within_turbine_capacity",
            share=profile.get("hydro.turbine_share"),
        )
        results.append(
            check_ror_clipped(record["run_of_river_clipped_twh"], record["run_of_river_twh"], lim("C-HY-03"))
        )
    out = paths.stage_network("hydro")
    out.parent.mkdir(parents=True, exist_ok=True)
    n.export_to_netcdf(out)
    summary = {
        "reference": name,
        "model_twh_before": round(float(before.sum()), 1),
        "ember_twh": ember_twh,
        "target_twh": round(float(goal.sum()), 1) if goal is not None else None,
        "reservoirs": int((n.storage_units.carrier == "hydro").sum()),
        "run_of_river_plants": int((n.generators.carrier == "ror").sum()),
        "pumped_storage_gw": round(float(n.storage_units.p_nom[n.storage_units.carrier == "PHS"].sum()) / 1e3, 2),
        "scaled": bool(record),
        **record,
    }
    return StageResult(
        outputs={"network": out},
        summary=summary,
        checks=results,
        provenance={"inputs": {"network": paths.stage_network("renewables")}, "sources": dict(refs.used)},
    )
