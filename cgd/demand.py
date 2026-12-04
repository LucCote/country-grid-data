"""Stage `demand`: hourly demand per bus (D-DM-01..05).

PyPSA-Earth splits DemandCast's national demand over buses by the population (40%) and
GDP (60%) of GADM units (level 2 by default). This stage then completes and calibrates it:
fills the short gap at the end of the source (D-DM-03), reuses the last source year for
later years (D-DM-04), and optionally replaces or scales the national level (D-DM-01, 05).
The bus split itself is never changed here.
"""

import shutil

import numpy as np

from . import checks, pypsa_earth, references, sources
from .checks.demand import check_annual_demand, check_peak, check_positive_hours
from .references import References
from .types import StageResult
from .util import digest, hours_of, keep_raw, replace_if_changed, save_json


def fill_tail(frame, year, national, max_gap):
    """Fill the UTC hours at the end of the source's last year that it lacks (D-DM-03).

    DemandCast stops at local midnight on its last 1 January, so the year ends a few UTC
    hours early (India 5, China 8) and PyPSA-Earth would attach zero load. The missing hours
    continue from the last available hour with the mean shape of the same hours in the three
    previous years, split over buses with the profile's own (fixed) bus shares.
    Returns (completed frame, record or None).
    """
    import pandas as pd

    missing = hours_of(year).difference(frame.index)
    if missing.empty or frame.index[0].year != year:
        return frame, None
    if len(missing) > max_gap or not missing.equals(hours_of(year)[-len(missing) :]):
        raise ValueError(f"Demand gap is not a short end-of-year tail ({len(missing)} h > {max_gap}): stop (D-DM-03)")
    last_hour = missing[0] - pd.Timedelta(hours=1)
    shapes = [
        national.reindex(missing - pd.DateOffset(years=b)).to_numpy() / national[last_hour - pd.DateOffset(years=b)]
        for b in (1, 2, 3)
    ]
    last_day = frame[frame.index > last_hour - pd.Timedelta(hours=24)]
    shares = last_day.div(last_day.sum(axis=1), axis=0)
    if float((shares.max() - shares.min()).abs().max()) > 1e-6:
        raise ValueError("Demand is not a fixed split of the national series over buses; inspect before filling")
    scale = float(last_day.sum(axis=1).iloc[-1] / national[last_hour])
    totals = national[last_hour] * np.mean(shapes, axis=0) * scale
    fill = pd.DataFrame(totals[:, None] * shares.iloc[-1].to_numpy()[None, :], index=missing, columns=frame.columns)
    completed = pd.concat([frame, fill]).sort_index()
    completed.index.name = frame.index.name
    return completed, {
        "filled_utc_hours": [str(t) for t in missing],
        "filled_total_mw": fill.sum(axis=1).round(1).tolist(),
    }


def demandcast_national(parquet, iso3):
    """DemandCast's national hourly series (MW, naive UTC)."""
    import pandas as pd

    raw = pd.read_parquet(parquet, filters=[("Entity code", "==", iso3)])
    return pd.Series(
        raw["Forecast load (MW)"].to_numpy(float), index=pd.to_datetime(raw["Time (UTC)"]).dt.tz_localize(None)
    ).sort_index()


def relabel_year(frame, year):
    """Use an earlier year's profile for `year`: 29 February dropped, or 28 February repeated."""
    import pandas as pd

    frame = frame[~((frame.index.month == 2) & (frame.index.day == 29))]
    hours = hours_of(year)
    if len(hours) > len(frame):  # the target is a leap year
        feb28 = (frame.index.month == 2) & (frame.index.day == 28)
        cut = int(np.flatnonzero(feb28)[-1]) + 1
        frame = pd.concat([frame.iloc[:cut], frame[feb28], frame.iloc[cut:]])
    frame = frame.copy()
    frame.index = hours
    frame.index.name = "time"
    return frame


def reshape_to_national(frame, national, year):
    """Replace the national total hour by hour with an official series, keeping each hour's bus split (D-DM-01)."""
    series = national.reindex(hours_of(year))
    if series.isna().any() or (series <= 0).any():
        raise ValueError(f"The national demand series does not cover every hour of {year} with positive values")
    return frame.mul((series / frame.sum(axis=1)).to_numpy(), axis=0)


def national_hourly(source):
    """A registered national hourly demand CSV (columns time, mw; UTC)."""
    import pandas as pd

    table = pd.read_csv(sources.path_of(source), parse_dates=["time"])
    return pd.Series(table.mw.to_numpy(float), index=table.time.dt.tz_localize(None)).sort_index()


def calibrate(frame, profile, year, refs, beyond):
    """Annual level (D-DM-04 beyond the source, D-DM-05 otherwise): returns (frame, factor or None, target)."""
    rule = profile.get("demand.beyond_source") if beyond else None
    level = profile.get("demand.annual_level")
    target = None
    if rule == "scale_to_ember" or level == "scale_to_ember":
        target = refs.demand_twh(year)
        if target is None:
            raise ValueError(f"Ember has no {year} demand to scale to")
    elif level == "scale_to_national":
        found = refs.national("annual_demand_twh", year)
        if found is None:
            raise ValueError(f"No national annual demand for {year} in national_statistics")
        target = found[0]
    if target is None:
        return frame, None, None
    factor = target * 1e6 / float(frame.to_numpy().sum())
    return frame * factor, factor, target


def transform(raw, profile, year, refs, parquet):
    """Every demand edit, rebuilt from PyPSA-Earth's raw output. Returns (frame, record)."""
    import pandas as pd

    last = references.demand_last_year()
    frame = pd.read_csv(raw, index_col=0, parse_dates=True)
    record = {"source": profile.get("demand.source"), "calendar_year_built": int(frame.index[0].year)}
    if frame.index[0].year == last and len(frame) < len(hours_of(last)):
        frame, record["tail"] = fill_tail(
            frame, last, demandcast_national(parquet, profile.iso3), profile.get("demand.max_tail_gap_hours")
        )
    if year > last:
        frame = relabel_year(frame, year)
        record["profile_of_year"] = last
    if profile.get("demand.source") == "national_hourly":
        frame = reshape_to_national(frame, national_hourly(profile.get("demand.national_source")), year)
    frame, factor, target = calibrate(frame, profile, year, refs, beyond=year > last)
    record.update(scale_factor=factor, scaled_to_twh=target)
    return frame, record


def run(profile, year, paths):
    """Run the demand stage for one year (see the module docstring)."""
    refs = References(profile.iso3)
    last = references.demand_last_year()
    config = pypsa_earth.write_config(profile, paths, refs, demand_only=year > last)
    pypsa_earth.workflow(paths.work, config, [f"resources/{paths.name}/demand_profiles.csv"], profile)
    csv, record_path = paths.resources / "demand_profiles.csv", paths.stage("demand") / "demand_record.json"
    raw = keep_raw(csv, record_path, "demand_profiles_raw.csv")
    frame, record = transform(raw, profile, year, refs, sources.path_of("demandcast"))
    tmp = csv.with_suffix(".tmp")
    edited = (
        record.get("tail")
        or record.get("profile_of_year")
        or record.get("scale_factor")
        or profile.get("demand.source") != "demandcast"
    )
    if edited:
        frame.to_csv(tmp)
    else:  # nothing to change: PyPSA-Earth's file as built
        shutil.copy2(raw, tmp)
    replace_if_changed(tmp, csv)
    record["output_sha256"] = digest(csv)
    save_json(record_path, record)

    total = frame.sum(axis=1)
    model_twh, peak_gw = float(total.sum()) / 1e6, float(total.max()) / 1e3
    national_twh = refs.national("annual_demand_twh", year)
    national_peak = refs.national("peak_demand_gw", year)
    results = [
        check_annual_demand(
            model_twh, refs.demand_twh(year), national_twh and national_twh[0], checks.limits(profile, "C-DM-01")
        ),
        check_peak(peak_gw, national_peak and national_peak[0], checks.limits(profile, "C-DM-02")),
        check_positive_hours(
            int((total <= 0).sum() + len(hours_of(year).difference(frame.index))), checks.limits(profile, "C-DM-04")
        ),
    ]
    summary = {
        "annual_twh": round(model_twh, 1),
        "ember_twh": refs.demand_twh(year),
        "peak_gw": round(peak_gw, 1),
        "mean_gw": round(float(total.mean()) / 1e3, 1),
        "buses": frame.shape[1],
        "tail_hours_filled": len((record.get("tail") or {}).get("filled_utc_hours", [])),
        "profile_of_year": record.get("profile_of_year", year),
        "scale_factor": record.get("scale_factor"),
    }
    return StageResult(
        outputs={"demand_profiles": csv, "demand_record": record_path},
        summary=summary,
        checks=results,
        provenance={"inputs": {"raw_profiles": raw}, "sources": dict(refs.used)},
    )
