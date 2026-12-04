"""Demand checks: annual level, peak, spatial split, missing hours."""

from . import deviation, make, no_reference, worst

MIN_NODE_SHARE = 0.01  # nodes below 1% of national load are too small to judge


def check_annual_demand(model_twh, ember_twh, national_twh, th):
    """C-DM-01: annual demand vs. Ember, and vs. national statistics when registered (D-DM-04, D-DM-05)."""
    results = {"Ember": deviation("C-DM-01", model_twh, ember_twh, th, "annual demand vs Ember", "TWh")}
    if national_twh is not None:
        results["national"] = deviation("C-DM-01", model_twh, national_twh, th, "annual demand vs national", "TWh")
    return worst("C-DM-01", results, "Annual demand")


def check_peak(model_gw, reported_gw, th):
    """C-DM-02: peak demand vs. the reported national peak (D-DM-05). India 2024: ~299 vs ~250 GW."""
    if reported_gw is None:
        return no_reference("C-DM-02", model_gw, f"Peak demand {model_gw:,.1f} GW")
    return deviation("C-DM-02", model_gw, reported_gw, th, "peak demand vs reported", "GW")


def check_node_population(load_share, pop_share, th):
    """C-DM-03: each node's share of load vs. its share of population (D-DM-02).

    `load_share` and `pop_share` map node -> share of the national total. A node with far
    more load than people (ratio > 3) is suspicious; GADM level 1 put 4-10 GW on remote
    Chinese nodes. Nodes below 1% of national load are not judged.
    """
    ratios = {}
    for node, share in load_share.items():
        if share >= MIN_NODE_SHARE:
            pop = pop_share.get(node, 0.0)
            ratios[node] = share / pop if pop > 0 else float("inf")
    if not ratios:
        return make("C-DM-03", "pass", None, None, "-", "No node above 1% of load to compare.")
    node = max(ratios, key=ratios.get)
    top = ratios[node]
    status = "fail" if top > th["fail"] else "warn" if top > th["warn"] else "pass"
    flagged = {n: round(r, 2) for n, r in sorted(ratios.items(), key=lambda kv: -kv[1]) if r > th["warn"]}
    return make(
        "C-DM-03",
        status,
        top,
        1.0,
        f"warn ratio > {th['warn']:g}, fail > {th['fail']:g}",
        f"Largest load/population ratio {top:.1f} at node {node} "
        f"({load_share[node]:.1%} of load, {pop_share.get(node, 0):.1%} of people); "
        f"{len(flagged)} nodes above {th['warn']:g}.",
        {"flagged": dict(list(flagged.items())[:15])},
    )


def check_positive_hours(bad_hours, th):
    """C-DM-04: every hour has positive demand; a zero tail means missing source hours (D-DM-03)."""
    status = "fail" if bad_hours > th["fail"] else "pass"
    return make("C-DM-04", status, bad_hours, 0, "fail on any", f"{bad_hours} hours with zero or negative demand.")
