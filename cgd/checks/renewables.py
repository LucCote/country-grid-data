"""Renewable checks: capacity and capacity factors against Ember."""

from . import deviation, worst

MIN_GW = 0.5


def check_re_capacity(model_gw, ember_gw, th):
    """C-RE-01: solar and wind capacity vs. Ember (D-RE-01)."""
    results = {
        k: deviation("C-RE-01", model_gw.get(k, 0.0), ember_gw.get(k), th, k, "GW")
        for k in ("Solar", "Wind")
        if max(model_gw.get(k, 0.0), ember_gw.get(k) or 0.0) >= MIN_GW
    }
    return worst("C-RE-01", results, "Solar and wind capacity vs Ember")


def check_capacity_factor(model_cf, ember_cf, th):
    """C-RE-02: annual capacity factor (available energy / capacity) vs. Ember generation / capacity (D-RE-02).

    Brazil wind: ~21% modelled vs ~40% real. Available energy is an upper bound on output
    (curtailment aside), so a model well below Ember means the weather conversion is off.
    """
    results = {}
    for k in ("Solar", "Wind"):
        if k in model_cf and ember_cf.get(k) is not None:
            r = deviation("C-RE-02", model_cf[k] * 100, ember_cf[k] * 100, th, f"{k} capacity factor", "%")
            results[k] = r
    return worst("C-RE-02", results, "Capacity factors vs Ember")
