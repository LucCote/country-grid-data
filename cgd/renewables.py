"""Stage `renewables`: solar and wind capacity and capacity factors (D-RE-01..03).

PyPSA-Earth places IRENA's capacity estimate over the country by resource quality; this
stage scales each technology's national total to the reference (Ember by default) and,
if a decision asks for it, scales the hourly availability so annual available energy on the
network's own (year-end) capacity equals Ember generation (D-RE-02). Scaling to Ember's
capacity factor instead (generation over mean capacity) would overshoot generation wherever
capacity grows fast within the year: China solar 2023 +22%. Both checks judge what leaves the
stage: C-RE-01 the capacity (it fails when the scaling could not be applied, e.g. a carrier
missing, or with irena_only),
C-RE-02 the capacity factors. IRENA's unscaled estimate is kept in the summary.
"""

import numpy as np

from . import checks
from .checks.renewables import check_capacity_factor, check_re_capacity
from .references import References
from .types import StageResult

TECHS = {"Solar": ["solar"], "Wind": ["onwind", "offwind-ac", "offwind-dc"]}


def capacity_gw(n):
    """Solar and wind capacity in GW."""
    return {k: float(n.generators.p_nom[n.generators.carrier.isin(c)].sum()) / 1e3 for k, c in TECHS.items()}


def capacity_factors(n):
    """Available energy / (capacity x hours) per technology."""
    pu = n.get_switchable_as_dense("Generator", "p_max_pu")
    out = {}
    for k, carriers in TECHS.items():
        gens = n.generators.index[n.generators.carrier.isin(carriers)]
        cap = float(n.generators.p_nom[gens].sum())
        if cap > 0:
            out[k] = float((pu[gens] * n.generators.p_nom[gens]).sum().sum()) / (cap * len(n.snapshots))
    return out


def scale_capacity(n, reference):
    """Scale each technology's built capacity to the reference GW; returns {tech: factor}."""
    factors = {}
    for k, carriers in TECHS.items():
        gens = n.generators.index[n.generators.carrier.isin(carriers)]
        model_gw = float(n.generators.p_nom[gens].sum()) / 1e3
        if k in reference and model_gw > 0:
            factors[k] = reference[k] / model_gw
            n.generators.loc[gens, "p_nom"] *= factors[k]
            n.generators.loc[gens, "p_nom_max"] = np.maximum(n.generators.p_nom_max[gens], n.generators.p_nom[gens])
    return factors


def scale_availability(n, model_cf, target_cf):
    """Scale hourly availability so each technology's capacity factor matches the target (D-RE-02).

    Availability cannot exceed 100%, so some energy may be clipped; returns
    {tech: {factor, clipped_share}}.
    """
    pu = n.get_switchable_as_dense("Generator", "p_max_pu")
    out = {}
    for k, carriers in TECHS.items():
        if k not in model_cf or target_cf.get(k) is None:
            continue
        gens = n.generators.index[n.generators.carrier.isin(carriers)]
        factor = target_cf[k] / model_cf[k]
        scaled = pu[gens] * factor
        n.generators_t.p_max_pu[gens] = scaled.clip(upper=1.0)
        lost = float(((scaled - scaled.clip(upper=1.0)) * n.generators.p_nom[gens]).sum().sum())
        out[k] = {
            "factor": round(factor, 3),
            "clipped_share": round(lost / float((scaled * n.generators.p_nom[gens]).sum().sum()), 4),
        }
    return out


def reference_capacity(profile, refs, year):
    """{technology: GW} that capacity is scaled to (D-RE-01), and where it came from."""
    choice = profile.get("renewables.capacity_reference")
    if choice == "irena_only":
        return {}, "IRENA estimate (unscaled)"
    if choice == "national":
        found = {k: refs.national(f"capacity_gw:{k}", year) for k in TECHS}
        return {k: v[0] for k, v in found.items() if v}, "national statistics"
    ember, used = refs.capacity(year)
    return {k: ember[k] for k in TECHS if k in ember}, f"Ember {used}"


def run(profile, year, paths):
    """Run the renewables stage for one year (see the module docstring)."""
    import pypsa

    refs = References(profile.iso3)
    n = pypsa.Network(paths.stage_network("network"))
    before = capacity_gw(n)
    reference, name = reference_capacity(profile, refs, year)
    factors = scale_capacity(n, reference)
    model_cf = capacity_factors(n)
    ember_cf = {k: refs.capacity_factor(year, k) for k in TECHS}
    availability = {}
    if profile.get("renewables.capacity_factors") == "scale_to_ember":
        hours = float(n.snapshot_weightings.generators.sum())
        generation = refs.generation(year)
        target_cf = {
            k: generation[k] * 1e3 / (gw * hours) for k, gw in capacity_gw(n).items() if gw > 0 and generation.get(k)
        }
        availability = scale_availability(n, model_cf, target_cf)
    final_cf = capacity_factors(n)
    out = paths.stage_network("renewables")
    out.parent.mkdir(parents=True, exist_ok=True)
    n.export_to_netcdf(out)
    ember_cap, _ = refs.capacity(year)
    results = [
        check_re_capacity(capacity_gw(n), {k: ember_cap.get(k) for k in TECHS}, checks.limits(profile, "C-RE-01")),
        check_capacity_factor(final_cf, ember_cf, checks.limits(profile, "C-RE-02")),
    ]
    summary = {
        "reference": name,
        "irena_estimate_gw": {k: round(v, 2) for k, v in before.items()},
        "capacity_gw": {k: round(v, 2) for k, v in capacity_gw(n).items()},
        "capacity_factor_as_weather": {k: round(v, 3) for k, v in model_cf.items()},
        "capacity_factor": {k: round(v, 3) for k, v in final_cf.items()},
        "ember_capacity_factor": {k: (round(v, 3) if v else None) for k, v in ember_cf.items()},
        "capacity_scale": {k: round(v, 3) for k, v in factors.items()},
        "availability_scale": availability,
    }
    return StageResult(
        outputs={"network": out},
        summary=summary,
        checks=results,
        provenance={"inputs": {"network": paths.stage_network("network")}, "sources": dict(refs.used)},
    )
