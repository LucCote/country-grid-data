"""Dispatch checks: generation mix, shedding left, line raises, solver resources, CO2, hydro spill."""

from . import deviation, make, worst

MIN_SUPPLY_SHARE = 0.05  # fuels below 5% of supply are not judged


def check_generation_mix(model_twh, ember_twh, th):
    """C-DS-01: dispatched generation by fuel vs. Ember generation, for fuels above 5% of supply."""
    total = sum(ember_twh.values()) or sum(model_twh.values())
    results = {}
    for group in sorted(set(model_twh) | set(ember_twh)):
        m, e = model_twh.get(group, 0.0), ember_twh.get(group, 0.0)
        if total and max(m, e) / total >= MIN_SUPPLY_SHARE:
            results[group] = deviation("C-DS-01", m, e, th, group, "TWh")
    return worst("C-DS-01", results, "Generation mix vs Ember")


def check_shedding(shed_mwh, demand_mwh, stop, th):
    """C-DS-02: shedding left after line raising, and why raising stopped (D-PL-07, D-DM-05, D-HY-01).

    Shedding that no line can relieve ('shedding_not_caused_by_lines') is a generation
    shortfall: look at the fleet, outages, demand level and hydro, not the grid.
    """
    share = shed_mwh / demand_mwh if demand_mwh else 0.0
    status = "fail" if share > th["fail"] else "warn" if shed_mwh > 1.0 else "pass"
    return make(
        "C-DS-02",
        status,
        share,
        0.0,
        f"warn on any, fail > {th['fail']:.0%} of demand",
        f"{shed_mwh / 1e3:,.1f} GWh shed ({share:.3%} of demand); line raising stopped: {stop}.",
        {"stop": stop, "shed_mwh": round(shed_mwh, 1)},
    )


def check_line_raises(max_ratio, added_gw_km, worst_line, th):
    """C-DS-03: largest line raise (x original) and total GW-km added (D-DM-02, D-DS-03).

    A 5x raise into a remote node usually points back to demand placement.
    """
    status = "fail" if max_ratio > th["fail"] else "warn" if max_ratio > th["warn"] else "pass"
    return make(
        "C-DS-03",
        status,
        max_ratio,
        1.0,
        f"warn > {th['warn']:g}x, fail > {th['fail']:g}x",
        f"Largest raise {max_ratio:.1f}x ({worst_line or 'none'}); {added_gw_km:,.1f} GW-km added.",
        {"added_gw_km": round(added_gw_km, 1), "line": worst_line},
    )


def check_resources(status_ok, peak_mem_gb, mem_limit_gb, seconds, time_limit_s, th):
    """C-DS-04: solver status, peak memory and run time vs. the dispatch's compute budget (profile resources).

    China at 200 nodes ran out of memory at 96 GB; size the next run from these numbers.
    """
    shares = {}
    if mem_limit_gb:
        shares["memory"] = peak_mem_gb / mem_limit_gb
    if time_limit_s:
        shares["time"] = seconds / time_limit_s
    top = max(shares.values()) if shares else 0.0
    status = "fail" if not status_ok or top >= th["fail"] else "warn" if top > th["warn"] else "pass"
    use = ", ".join(f"{k} {v:.0%}" for k, v in shares.items()) or "no budget known"
    return make(
        "C-DS-04",
        status,
        top,
        None,
        f"warn > {th['warn']:.0%} of a limit, fail on error or limit",
        f"Solver {'ok' if status_ok else 'failed'}; peak memory {peak_mem_gb:.1f} GB, "
        f"{seconds / 3600:.1f} h; use of limits: {use}.",
        {k: round(v, 3) for k, v in shares.items()},
    )


def check_fossil_co2(model_mt, ember_mt, th):
    """C-DS-05: CO2 of the dispatch (output / efficiency x carrier factor) vs. Ember's fossil CO2
    (D-HY-01, D-HY-03, D-RE-02, D-PL-07, D-DS-05).

    The mix check (C-DS-01) can pass fuel by fuel while emissions are off: China's hydro
    short by a third, filled by coal, gave +13-19% CO2 in every year.
    """
    if ember_mt is None:
        return make(
            "C-DS-05", "warn", model_mt, None, "no reference", f"Dispatch CO2 {model_mt:,.0f} Mt; Ember has no figure."
        )
    return deviation("C-DS-05", model_mt, ember_mt, th, "fossil CO2 vs Ember", "Mt")


def check_hydro_spill(spill_twh, inflow_twh, th):
    """C-DS-06: reservoir inflow spilled in the dispatch, as a share of inflow (D-HY-01, D-HY-03).

    Spill means the reservoirs cannot hold or pass the water they are given: storage hours
    too short for the inflow's timing, or inflow placed at units too small for it. India,
    China and Brazil spilled 25-50% of the inflow scaled to Ember, so hydro came out at
    0.55-0.71x Ember and thermal plants filled the gap.
    """
    share = spill_twh / inflow_twh if inflow_twh > 0 else 0.0
    status = "fail" if share > th["fail"] else "warn" if share > th["warn"] else "pass"
    return make(
        "C-DS-06",
        status,
        share,
        0.0,
        f"warn > {th['warn']:.0%}, fail > {th['fail']:.0%}",
        f"{spill_twh:,.1f} of {inflow_twh:,.1f} TWh of reservoir inflow spilled ({share:.0%}).",
    )
