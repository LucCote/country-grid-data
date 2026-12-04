"""Power plant checks: fleet against Ember, old-database capacity, lost plants, pumped storage, margin."""

from . import deviation, make, no_reference, worst

MIN_GW = 0.5  # categories below this in both model and reference are not judged


def check_capacity_by_fuel(model_gw, ember_gw, th):
    """C-PL-01: capacity by fuel (Ember categories) after cleanup, vs. Ember (D-PL-03..05).

    India before cleanup: 'oil' 61 GW vs Ember's other fossil 17 GW.
    """
    results = {}
    for group in sorted(set(model_gw) | set(ember_gw)):
        m, e = model_gw.get(group, 0.0), ember_gw.get(group)
        if max(m, e or 0) < MIN_GW:
            continue
        results[group] = deviation("C-PL-01", m, e if e is not None else 0.0, th, group, "GW")
    return worst("C-PL-01", results, "Capacity by fuel vs Ember")


def check_old_only(old_only_gw, total_gw, th):
    """C-PL-02: capacity found only in old databases (GEO/GPD/CARMA), by fuel (D-PL-04).

    Those databases are superseded by GEM and hold duplicates and wrong fuels (India).
    """
    results = {}
    for group, total in total_gw.items():
        if total < MIN_GW:
            continue
        share = old_only_gw.get(group, 0.0) / total
        status = "fail" if share > th["fail"] else "warn" if share > th["warn"] else "pass"
        results[group] = make(
            "C-PL-02",
            status,
            share,
            None,
            f"warn > {th['warn']:.0%}, fail > {th['fail']:.0%}",
            f"{share:.0%} of {total:,.1f} GW only in old databases",
        )
    return worst("C-PL-02", results, "Old-database-only capacity")


def check_imputed_dates(imputed_gw, total_gw, th):
    """C-PL-06: capacity whose commissioning year powerplantmatching filled in, by fuel (D-PL-08).

    The network does not depend on these dates (fleets are scaled to Ember), but every
    vintage-based quantity does: a build margin drawn from the list would order these
    plants by a made-up year. India 2020: 56% of listed solar, 47% of wind. Warn only.
    """
    results = {}
    for group, total in total_gw.items():
        if total < MIN_GW:
            continue
        share = imputed_gw.get(group, 0.0) / total
        status = "warn" if share > th["warn"] else "pass"
        results[group] = make(
            "C-PL-06",
            status,
            share,
            None,
            f"warn > {th['warn']:.0%}",
            f"{share:.0%} of {total:,.1f} GW with a filled-in commissioning year",
        )
    return worst("C-PL-06", results, "Capacity with a filled-in commissioning year (flagged DateIn_imputed)")


def check_capacity_lost(plant_gw, network_gw, th):
    """C-PL-03: plant capacity lost between the plant list and the network, by carrier (D-PL-02).

    PyPSA-Earth silently drops plants whose fuel it does not know (all bioenergy, before
    the relabel). Warn above 1 GW in total; fail when a carrier loses over 5%.
    """
    lost = {g: plant_gw[g] - network_gw.get(g, 0.0) for g in plant_gw if plant_gw[g] > 0}
    total = sum(max(v, 0.0) for v in lost.values())
    shares = {g: max(v, 0.0) / plant_gw[g] for g, v in lost.items()}
    bad = {g: s for g, s in shares.items() if s > th["fail"] and lost[g] > 0.05}
    status = "fail" if bad else "warn" if total > th["warn"] else "pass"
    text = ", ".join(
        f"{g} {lost[g]:,.1f} GW ({shares[g]:.0%})" for g in sorted(lost, key=lost.get, reverse=True) if lost[g] > 0.05
    )
    return make(
        "C-PL-03",
        status,
        total,
        0.0,
        f"warn > {th['warn']:g} GW, fail > {th['fail']:.0%} of a fuel",
        f"{total:,.1f} GW lost between plant list and network" + (f": {text}." if text else "."),
        {"lost_gw": {g: round(v, 2) for g, v in lost.items()}},
    )


def check_pumped_storage(model_gw, reference_gw, th):
    """C-PL-04: pumped storage vs. national statistics or IHA (D-PL-06). China: ~81 vs ~31 GW."""
    if reference_gw is None:
        if model_gw < MIN_GW:
            return make("C-PL-04", "pass", model_gw, None, "-", f"Pumped storage {model_gw:.1f} GW (negligible).")
        return no_reference("C-PL-04", model_gw, f"Pumped storage {model_gw:,.1f} GW")
    return deviation("C-PL-04", model_gw, reference_gw, th, "pumped storage vs reference", "GW")


def check_firm_margin(firm_gw, peak_gw, th):
    """C-PL-05: firm capacity margin (firm - peak) / peak (D-PL-05, D-PL-07, D-DM-05).

    Above ~60% nothing can ever be shed (India ~55% with no outages); below -10% the
    fleet cannot meet peak even with perfect renewables and hydro.
    """
    margin = (firm_gw - peak_gw) / peak_gw
    low, high = th["warn"]
    status = "fail" if margin < th["fail"] else "warn" if (margin < low or margin > high) else "pass"
    return make(
        "C-PL-05",
        status,
        margin,
        None,
        f"warn < {low:.0%} or > {high:.0%}, fail < {th['fail']:.0%}",
        f"Firm capacity {firm_gw:,.1f} GW vs peak {peak_gw:,.1f} GW: margin {margin:+.0%}.",
    )
