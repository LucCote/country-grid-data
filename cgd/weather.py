"""Stage `weather`: the year's hourly ERA5 cutout for the profile's box (D-WX-01, D-WX-02).

ncar_era5 (default) reads only the bytes covering the box from NCAR's public S3 copy of
ERA5 and regrids it bilinearly from 0.25 to 0.3 degrees; copernicus_cds builds the same
cutout with atlite from the Copernicus Climate Data Store (needs a CDS API key). In a
one-month benchmark against the CDS download, aggregate solar, wind and runoff profiles
matched (95th-percentile wind capacity-factor difference 0.002 per cell), though relative
wind differences in low-resource cells reached 6%.
"""

import logging
import socket

from . import checks
from .checks.weather import check_box_coverage, check_cutout_complete
from .pypsa_earth import RESOLUTION
from .types import StageResult
from .util import digest, load_json, save_json, stamp


def download(profile, year, paths):
    """Download the cutout unless a complete one for the same box and source exists."""
    box, source = profile.get("weather.box"), profile.get("weather.source")
    status_file = paths.weather / f"status_{year}.json"
    state = load_json(status_file, {})
    if (
        state.get("status") == "complete"
        and paths.cutout.exists()
        and state.get("box") == box
        and state.get("source") == source
    ):
        return state
    state = {
        "year": year,
        "box": box,
        "source": source,
        "started_utc": stamp(),
        "host": socket.gethostname(),
    }

    def progress(month):
        """Record the month being downloaded."""
        state.update(status="downloading", current=f"{year}-{month:02d}", updated_utc=stamp())
        save_json(status_file, state)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if source == "ncar_era5":
        from .ncar_era5 import download_year

        result = download_year(box["x"], box["y"], year, paths.weather, profile.iso3, progress=progress)
    else:
        result = download_cds(box, year, paths.cutout)
    state.update(status="complete", sha256=result["sha256"], finished_utc=stamp())
    save_json(status_file, state)
    return state


def download_cds(box, year, target):
    """The same cutout built by atlite from the Copernicus CDS (as PyPSA-Earth's build_cutout does)."""
    import atlite

    target.parent.mkdir(parents=True, exist_ok=True)
    cutout = atlite.Cutout(
        str(target), module="era5", x=slice(*box["x"]), y=slice(*box["y"]), dx=RESOLUTION, dy=RESOLUTION, time=str(year)
    )
    cutout.prepare()
    return {"path": str(target), "sha256": digest(target)}


def inspect_cutout(path, year):
    """(missing hours, missing atlite variables, grid cells with any non-finite value)."""
    import numpy as np
    import xarray as xr
    from atlite.datasets.era5 import features

    from .util import hours_of

    with xr.open_dataset(path, chunks={"time": 744}) as cutout:
        missing_hours = len(hours_of(year).difference(cutout.indexes["time"]))
        missing_vars = sorted({v for names in features.values() for v in names} - set(cutout.data_vars))
        bad = None
        for name in cutout.data_vars:
            var = cutout[name]
            flag = (~np.isfinite(var)).any("time") if "time" in var.dims else ~np.isfinite(var)
            bad = flag if bad is None else (bad | flag)
        empty = int(bad.sum().compute()) if bad is not None else 0
    return missing_hours, missing_vars, empty


def box_coverage(regions, box):
    """Share of the regions' area (equal-area projection) inside the box."""
    from shapely.geometry import box as rectangle

    union = regions.to_crs(4326).union_all()
    inside = union.intersection(rectangle(box["x"][0], box["y"][0], box["x"][1], box["y"][1]))
    import geopandas as gpd

    areas = gpd.GeoSeries([union, inside], crs=4326).to_crs(6933).area
    return float(areas.iloc[1] / areas.iloc[0]) if areas.iloc[0] > 0 else 1.0


def coverage_check(profile, region_files):
    """C-WX-02 from bus-region files, or None if none exists yet."""
    import geopandas as gpd
    import pandas as pd

    frames = [gpd.read_file(f) for f in region_files if f.exists()]
    if not frames:
        return None
    regions = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=frames[0].crs)
    return check_box_coverage(box_coverage(regions, profile.get("weather.box")), checks.limits(profile, "C-WX-02"))


def run(profile, year, paths):
    """Run the weather stage for one year (see the module docstring)."""
    if profile.get("weather.box") is None:
        raise ValueError("weather.box is not set; run `cgd survey` first (D-WX-01)")
    state = download(profile, year, paths)
    if digest(paths.cutout) != state["sha256"]:
        raise ValueError(f"Weather file changed since download: {paths.cutout}")
    hours, variables, cells = inspect_cutout(paths.cutout, year)
    results = [check_cutout_complete(hours, variables, cells, checks.limits(profile, "C-WX-01"))]
    anchor = paths.for_year(profile.anchor)
    coverage = coverage_check(
        profile,
        [
            anchor.resources / "bus_regions/regions_onshore.geojson",
            anchor.resources / "bus_regions/regions_offshore.geojson",
        ],
    )
    if coverage:
        results.append(coverage)
    summary = {
        "box": profile.get("weather.box"),
        "source": profile.get("weather.source"),
        "size_gb": round(paths.cutout.stat().st_size / 1e9, 2),
        "missing_hours": hours,
        "missing_variables": variables,
        "cells_with_gaps": cells,
    }
    return StageResult(
        outputs={"cutout": paths.cutout},
        summary=summary,
        checks=results,
        provenance={"box": profile.get("weather.box"), "weather_source": profile.get("weather.source")},
    )
