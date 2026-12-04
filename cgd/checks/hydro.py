"""Hydro checks: water in every month, annual energy before scaling, energy lost to the cap."""

from . import deviation, make


def check_hydro_monthly_positive(monthly_twh, th):
    """C-HY-01: hydro energy (inflow + run-of-river) is positive in every month (D-HY-01, D-HY-02).

    IRENA's 2025H2 extract lists 2024 capacity without generation; PyPSA-Earth read that
    as zero and removed all hydro in 2024-25.
    """
    dry = [m + 1 for m, v in enumerate(monthly_twh) if not v > 0]
    status = "fail" if len(dry) > th["fail"] else "pass"
    return make(
        "C-HY-01",
        status,
        len(dry),
        0,
        "fail on any month without water",
        f"{len(dry)} months without hydro energy" + (f" (months {dry})." if dry else "."),
    )


def check_hydro_annual(model_twh, ember_twh, th):
    """C-HY-02: annual hydro energy before the monthly scaling vs. Ember hydro generation (D-HY-01)."""
    return deviation("C-HY-02", model_twh, ember_twh, th, "hydro energy before scaling vs Ember generation", "TWh")


def check_ror_clipped(clipped_twh, ror_twh, th):
    """C-HY-03: run-of-river energy lost to the 100% availability cap after scaling (D-HY-01).

    Brazil 2023 lost 1.65 TWh: the scaling asks run-of-river for more than its capacity.
    """
    share = clipped_twh / ror_twh if ror_twh > 0 else 0.0
    status = "fail" if share > th["fail"] else "warn" if share > th["warn"] else "pass"
    return make(
        "C-HY-03",
        status,
        share,
        0.0,
        f"warn > {th['warn']:.0%}, fail > {th['fail']:.0%}",
        f"{clipped_twh:,.2f} TWh of run-of-river energy clipped at 100% availability ({share:.1%}).",
    )
