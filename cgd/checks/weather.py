"""Weather checks: the cutout is complete and covers the country."""

from . import make


def check_cutout_complete(missing_hours, missing_variables, empty_cells, th):
    """C-WX-01: every hour of the year, every atlite variable, every cell of the requested grid.

    A gap here corrupts every capacity factor and inflow downstream; rerun the weather stage.
    """
    problems = []
    if missing_hours:
        problems.append(f"{missing_hours} hours missing")
    if missing_variables:
        problems.append(f"variables missing: {', '.join(missing_variables)}")
    if empty_cells:
        problems.append(f"{empty_cells} grid cells with missing values")
    count = missing_hours + len(missing_variables) + empty_cells
    status = "fail" if count > th["fail"] else "pass"
    message = "Cutout: " + ("; ".join(problems) if problems else "every hour, variable and grid cell present.")
    return make("C-WX-01", status, count, 0, "fail on anything missing", message)


def check_box_coverage(share_inside, th):
    """C-WX-02: share of the country's bus-region area inside the weather box (D-WX-01).

    Regions outside the box get no weather, so their renewables and hydro are lost.
    """
    status = "fail" if share_inside < th["fail"] else "warn" if share_inside < th["warn"] else "pass"
    return make(
        "C-WX-02",
        status,
        share_inside,
        1.0,
        f"warn < {th['warn']:.0%}, fail < {th['fail']:.0%}",
        f"Weather box covers {share_inside:.1%} of the bus regions' area.",
    )
