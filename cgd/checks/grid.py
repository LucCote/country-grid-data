"""Grid checks: connectivity, converter buses, node count, sameness across years."""

from . import make


def check_connected_parts(parts, th):
    """C-GR-01: connected parts of the grid (lines and links), with their load and generation.

    `parts` is a list of {"buses", "load_mw", "gen_mw"}. More than one part with load is
    a warning (islands, D-GR-03); a part with load and no generation cannot be served (fail).
    China before the converter merge had 172 parts.
    """
    loaded = [p for p in parts if p["load_mw"] > 0]
    stranded = [p for p in loaded if p["gen_mw"] <= 0]
    status = "fail" if stranded else "warn" if len(loaded) > th["warn"] else "pass"
    message = (
        f"{len(parts)} connected parts, {len(loaded)} with load"
        + (
            f"; {len(stranded)} with load but no generation ({sum(p['load_mw'] for p in stranded):,.0f} MW mean load)"
            if stranded
            else ""
        )
        + "."
    )
    return make(
        "C-GR-01",
        status,
        len(loaded),
        1,
        f"warn > {th['warn']} part with load; fail: load without generation",
        message,
        {"parts": len(parts), "with_load": len(loaded), "stranded": len(stranded)},
    )


def check_dc_buses(dc_buses, th):
    """C-GR-02: DC (converter) buses left before clustering (D-GR-02).

    Each would take a cluster of its own (China: 171 of 200).
    """
    status = "warn" if dc_buses > th["warn"] else "pass"
    return make("C-GR-02", status, dc_buses, 0, "warn > 0", f"{dc_buses} DC converter buses left before clustering.")


def check_backbone_nodes(ac_nodes, requested, th):
    """C-GR-03: nodes the AC backbone gets after clustering, vs. the requested number (D-GR-01..03)."""
    share = ac_nodes / requested if requested else 0.0
    status = "fail" if share < th["fail"] else "warn" if share < th["warn"] else "pass"
    return make(
        "C-GR-03",
        status,
        ac_nodes,
        requested,
        f"warn < {th['warn']:.0%}, fail < {th['fail']:.0%}",
        f"AC backbone has {ac_nodes} of {requested} requested nodes ({share:.0%}).",
    )


def check_grid_vs_anchor(gw_km, anchor_gw_km, th):
    """C-GR-04: total line capacity (GW-km) vs. the anchor year; years share one grid (D-GR-04)."""
    if anchor_gw_km is None:
        return make("C-GR-04", "pass", gw_km, None, "anchor year", f"Anchor year: {gw_km:,.0f} GW-km of lines.")
    change = abs(gw_km / anchor_gw_km - 1) if anchor_gw_km else float(gw_km != 0)
    status = "warn" if change > th["warn"] else "pass"
    return make(
        "C-GR-04",
        status,
        gw_km,
        anchor_gw_km,
        "warn if different",
        f"Lines {gw_km:,.0f} GW-km vs anchor year {anchor_gw_km:,.0f} GW-km ({change:.2%} different).",
    )
