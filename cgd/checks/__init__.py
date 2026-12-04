"""Diagnostic checks (docs/checks.md): model numbers against independent references.

Each check is a pure function of plain numbers (computed by its stage from the network
and from references.py) and a threshold dict; it returns a CheckResult. Thresholds below
are docs/checks.md's starting points; a profile may override them (`thresholds:`), and that
override is a decision.
"""

from ..types import CheckResult

# check id -> default thresholds. Relative checks: |model/reference - 1|.
THRESHOLDS = {
    "C-WX-01": {"fail": 0},  # missing hours/variables/grid cells
    "C-WX-02": {"warn": 1.0, "fail": 0.98},  # share of bus-region area inside the box
    "C-GR-01": {"warn": 1},  # connected parts with load
    "C-GR-02": {"warn": 0},  # DC buses left before clustering
    "C-GR-03": {"warn": 0.9, "fail": 0.5},  # AC nodes / requested
    "C-GR-04": {"warn": 1e-6},  # relative change of GW-km vs the anchor year
    "C-DM-01": {"warn": 0.05, "fail": 0.15},
    "C-DM-02": {"warn": 0.10, "fail": 0.25},
    "C-DM-03": {"warn": 3.0, "fail": 10.0},  # node load share / population share
    "C-DM-04": {"fail": 0},  # hours with zero or negative demand
    "C-PL-01": {"warn": 0.10, "fail": 0.30},
    "C-PL-02": {"warn": 0.10, "fail": 0.30},  # share of a fuel only in old databases
    "C-PL-03": {"warn": 1.0, "fail": 0.05},  # GW lost (warn), share of a fuel lost (fail)
    "C-PL-04": {"warn": 0.25, "fail": 1.0},
    "C-PL-05": {"warn": [0.05, 0.60], "fail": -0.10},  # firm margin
    "C-PL-06": {"warn": 0.10},  # share of a fuel with a filled-in commissioning year
    "C-RE-01": {"warn": 0.05, "fail": 0.20},
    "C-RE-02": {"warn": 0.25, "fail": 0.50},
    "C-HY-01": {"fail": 0},  # months with no hydro energy
    "C-HY-02": {"warn": 0.20, "fail": 0.50},
    "C-HY-03": {"warn": 0.02, "fail": 0.10},  # share of run-of-river energy clipped
    "C-DS-01": {"warn": 0.20, "fail": 0.50},  # for fuels above 5% of supply
    "C-DS-02": {"warn": 0.0, "fail": 0.01},  # shed share of demand
    "C-DS-03": {"warn": 5.0, "fail": 20.0},  # largest raise (x)
    "C-DS-04": {"warn": 0.70, "fail": 1.0},  # share of the dispatch's memory / time budget
    "C-DS-05": {"warn": 0.10, "fail": 0.25},  # fossil CO2 vs Ember
    "C-DS-06": {"warn": 0.05, "fail": 0.20},  # share of reservoir inflow spilled
}

# check id -> decisions that address it (docs/checks.md "Addressed by")
ADDRESSED_BY = {
    "C-WX-01": [],
    "C-WX-02": ["D-WX-01"],
    "C-GR-01": ["D-GR-02", "D-GR-03"],
    "C-GR-02": ["D-GR-02"],
    "C-GR-03": ["D-GR-01", "D-GR-02", "D-GR-03"],
    "C-GR-04": ["D-GR-04"],
    "C-DM-01": ["D-DM-04", "D-DM-05"],
    "C-DM-02": ["D-DM-05"],
    "C-DM-03": ["D-DM-02"],
    "C-DM-04": ["D-DM-03"],
    "C-PL-01": ["D-PL-03", "D-PL-04", "D-PL-05"],
    "C-PL-02": ["D-PL-04"],
    "C-PL-03": ["D-PL-02"],
    "C-PL-04": ["D-PL-06"],
    "C-PL-05": ["D-PL-05", "D-PL-07", "D-DM-05"],
    "C-PL-06": ["D-PL-08"],
    "C-RE-01": ["D-RE-01"],
    "C-RE-02": ["D-RE-02"],
    "C-HY-01": ["D-HY-01", "D-HY-02"],
    "C-HY-02": ["D-HY-01"],
    "C-HY-03": ["D-HY-01"],
    "C-DS-01": ["D-PL-05", "D-PL-07", "D-PL-09", "D-RE-02", "D-DS-05"],
    "C-DS-02": ["D-PL-07", "D-DM-05", "D-HY-01"],
    "C-DS-03": ["D-DM-02", "D-DS-03"],
    "C-DS-04": [],
    "C-DS-05": ["D-HY-01", "D-HY-03", "D-RE-02", "D-PL-07", "D-DS-05"],
    "C-DS-06": ["D-HY-01", "D-HY-03"],
}


def limits(profile, check_id):
    """The thresholds in force for a check: defaults, then the profile's override."""
    override = (profile.data.get("thresholds") or {}).get(check_id, {}) if profile is not None else {}
    return {**THRESHOLDS[check_id], **override}


def make(check_id, status, value, reference, threshold, message, detail=None):
    """A CheckResult carrying the decisions that address this check."""
    return CheckResult(
        id=check_id,
        status=status,
        value=None if value is None else float(value),
        reference=None if reference is None else float(reference),
        threshold=threshold,
        message=message,
        decisions=list(ADDRESSED_BY[check_id]),
        detail=detail or {},
    )


def no_reference(check_id, value, what):
    """A check whose reference is not registered: a warning, so it is answered explicitly."""
    return make(
        check_id,
        "warn",
        value,
        None,
        "reference needed",
        f"{what}: no reference registered for this country and year; register one or accept.",
    )


def deviation(check_id, value, reference, th, what, unit):
    """± relative deviation of a model value from its reference."""
    if reference is None:
        return no_reference(check_id, value, what)
    if reference == 0:
        status = "pass" if abs(value) < 1e-9 else "fail"
        return make(
            check_id, status, value, reference, "reference is zero", f"{what}: model {value:.3g} {unit}, reference 0."
        )
    dev = value / reference - 1
    status = "fail" if abs(dev) > th["fail"] else "warn" if abs(dev) > th["warn"] else "pass"
    text = f"warn ±{th['warn']:.0%}, fail ±{th['fail']:.0%}"
    return make(
        check_id,
        status,
        value,
        reference,
        text,
        f"{what}: model {value:,.1f} {unit} vs reference {reference:,.1f} {unit} ({dev:+.1%}).",
    )


def worst(check_id, results, what):
    """Combine per-item results (e.g. per fuel) into one CheckResult: the worst status wins."""
    order = {"pass": 0, "warn": 1, "fail": 2}
    if not results:
        return make(check_id, "pass", None, None, "-", f"{what}: nothing to compare.")
    top = max(results.values(), key=lambda r: order[r.status])
    flagged = [
        r.message if r.message.startswith(str(k)) else f"{k}: {r.message}"
        for k, r in results.items()
        if r.status != "pass"
    ]
    message = f"{what}: " + ("; ".join(flagged) if flagged else f"all {len(results)} within thresholds.")
    detail = {k: {"status": r.status, "value": r.value, "reference": r.reference} for k, r in results.items()}
    return make(check_id, top.status, top.value, top.reference, top.threshold, message, detail)
