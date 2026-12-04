"""A year of ERA5 weather for a lon/lat box, as an atlite cutout, from NCAR's public S3 copy.

NCAR stores ERA5 as global files per variable and month. Only the bytes covering the box
are read (HTTP range requests); the native 0.25 degree fields are interpolated bilinearly to
the cutout grid, and atlite's own ERA5 conversions turn them into its features (wind,
influx, temperature, runoff, height). Each month is saved as it finishes, so an interrupted
download resumes; the twelve months are then joined into one file.

    from era5 import download_year
    download_year(x=(67, 99), y=(5, 38), year=2021, folder=Path("weather/india"), name="india")

Forecast accumulations (radiation, runoff) are ERA5 hourly amounts for the hour ending at
each forecast step, so they are used without differencing:
https://confluence.ecmwf.int/pages/viewpage.action?pageId=699688622
"""
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import io
import json
import logging
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import h5netcdf
import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import xarray as xr

BUCKET = "https://nsf-ncar-era5.s3.us-west-2.amazonaws.com/"
ANALYSIS, ACCUMULATED, STATIC = "e5.oper.an.sfc", "e5.oper.fc.sfc.accumu", "e5.oper.invariant"
# our name: (NCAR product, NCAR code in the file name, variable inside the file)
VARIABLES = {
    "u10": (ANALYSIS, "128_165_10u", "VAR_10U"),
    "v10": (ANALYSIS, "128_166_10v", "VAR_10V"),
    "u100": (ANALYSIS, "228_246_100u", "VAR_100U"),
    "v100": (ANALYSIS, "228_247_100v", "VAR_100V"),
    "fsr": (ANALYSIS, "128_244_fsr", "FSR"),
    "t2m": (ANALYSIS, "128_167_2t", "VAR_2T"),
    "d2m": (ANALYSIS, "128_168_2d", "VAR_2D"),
    "stl4": (ANALYSIS, "128_236_stl4", "STL4"),
    "ssrd": (ACCUMULATED, "128_169_ssrd", "SSRD"),
    "ssr": (ACCUMULATED, "128_176_ssr", "SSR"),
    "tisr": (ACCUMULATED, "128_212_tisr", "TISR"),
    "fdir": (ACCUMULATED, "228_021_fdir", "FDIR"),
    "ro": (ACCUMULATED, "128_205_ro", "RO"),
    "z": (STATIC, "128_129_z", "Z"),
}
log = logging.getLogger(__name__)


def digest(path):
    h = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def http_session():
    session = requests.Session()
    retry = Retry(total=4, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504], allowed_methods=["GET"])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


# ------------------------------------------------------------------ reading remote files

class RemoteFile(io.RawIOBase):
    """A seekable, read-only view of one S3 object; every read is an HTTP range request.

    Small reads (netCDF metadata) are served from a cache of 64 kB blocks. Requests are
    conditional on the object's ETag, so a file changing mid-download raises an error.
    """
    BLOCK = 65536

    def __init__(self, item):
        super().__init__()
        self.item, self.position = item, 0
        self.session = http_session()
        self.cache = OrderedDict()

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        base = {0: 0, 1: self.position, 2: self.item["size"]}[whence]
        self.position = base + offset
        return self.position

    def fetch(self, start, stop):
        headers = {"Range": f"bytes={start}-{stop - 1}", "If-Match": self.item["etag"], "Accept-Encoding": "identity"}
        for attempt in range(3):
            try:
                with self.session.get(BUCKET + self.item["key"], headers=headers, stream=True, timeout=(10, 90)) as r:
                    r.raise_for_status()
                    if r.status_code != 206:
                        raise IOError("server ignored the byte range")
                    data = r.raw.read(stop - start + 1)
                    if len(data) != stop - start:
                        raise IOError("truncated response")
                    return data
            except (requests.RequestException, IOError):
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)

    def read(self, size=-1):
        if size is None or size < 0:
            raise ValueError("unbounded remote reads are not allowed")
        start, stop = self.position, min(self.position + size, self.item["size"])
        if stop <= start:
            return b""
        block = start // self.BLOCK * self.BLOCK
        if size < self.BLOCK and (stop - 1) // self.BLOCK * self.BLOCK == block:     # small read: cached block
            if block not in self.cache:
                self.cache[block] = self.fetch(block, min(block + self.BLOCK, self.item["size"]))
                if len(self.cache) > 32:
                    self.cache.popitem(last=False)
            data = self.cache[block][start - block:stop - block]
        else:
            data = self.fetch(start, stop)
        self.position = stop
        return data

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def close(self):
        self.session.close()
        super().close()


def list_objects(product, month, folder):
    """NCAR's files for a product and month ('YYYYMM', None for static), cached as JSON."""
    path = folder / f"{product}-{month or 'static'}.json"
    if path.exists():
        return json.loads(path.read_text())
    ns = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
    objects, token = [], None
    with http_session() as client:
        while True:
            params = {"list-type": 2, "prefix": f"{product}/{month + '/' if month else ''}", "max-keys": 1000}
            if token:
                params["continuation-token"] = token
            response = client.get(BUCKET, params=params, timeout=(10, 60))
            response.raise_for_status()
            root = ET.fromstring(response.content)
            objects += [{"key": o.findtext("s:Key", namespaces=ns), "size": int(o.findtext("s:Size", namespaces=ns)),
                         "etag": o.findtext("s:ETag", namespaces=ns)} for o in root.findall("s:Contents", ns)]
            token = root.findtext("s:NextContinuationToken", namespaces=ns)
            if not token:
                break
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(objects))
    return objects


def files_for(variable, start, end, folder):
    """The NCAR files holding `variable` for [start, end). Accumulations also need the
    previous month: its last forecast (18 UTC) supplies the first hours of this month."""
    product, code, _ = VARIABLES[variable]
    if product == STATIC:
        months = [None]
    elif product == ACCUMULATED:
        months = [(start - pd.offsets.MonthBegin(1)).strftime("%Y%m"), start.strftime("%Y%m")]
    else:
        months = [start.strftime("%Y%m")]
    selected = []
    for month in months:
        for item in list_objects(product, month, folder):
            if f".{code}.ll025sc." not in item["key"]:
                continue
            first, last = (pd.to_datetime(t, format="%Y%m%d%H") for t in item["key"].rsplit(".", 2)[-2].split("_"))
            if product == STATIC or (first < end and last + pd.Timedelta(hours=12) >= start):
                selected.append(item)
    if not selected:
        raise ValueError(f"No NCAR files for {variable} {start:%Y-%m}")
    return selected


def index_range(values, low, high):
    """Source rows/columns covering [low, high] plus one 0.25 degree cell on each side."""
    indices = np.flatnonzero((values >= low - .25 - 1e-7) & (values <= high + .25 + 1e-7))
    if len(indices) < 2 or not np.all(np.diff(indices) == 1):
        raise ValueError("box not covered by a contiguous part of the source grid")
    return slice(int(indices[0]), int(indices[-1]) + 1)


def column_runs(lon_all, x):
    """Source columns covering the box's longitudes plus one 0.25 degree cell on each side.

    Returns (slices, longitudes): contiguous runs of source columns, west to east, and each column's
    longitude in the box's own frame (-180..180 if the box has negative longitudes, else 0..360). A box
    across 0 degrees (Western Europe, -6..18) takes two runs: the end of NCAR's 0..360 grid, then its start.
    """
    lon = np.asarray(lon_all, dtype=float)
    if max(x) - min(x) > 180:
        raise ValueError("boxes wider than 180 degrees are not supported")
    frame = np.where(lon > 180, lon - 360, lon) if min(x) < 0 else lon
    idx = np.flatnonzero((frame >= min(x) - .25 - 1e-7) & (frame <= max(x) + .25 + 1e-7))
    if len(idx) < 2:
        raise ValueError("box not covered by the source grid")
    runs = np.split(idx, np.flatnonzero(np.diff(idx) != 1) + 1)
    if len(runs) > 2:
        raise ValueError("box not covered by at most two contiguous parts of the source grid")
    runs = sorted(runs, key=lambda r: frame[r[0]])
    slices = [slice(int(r[0]), int(r[-1]) + 1) for r in runs]
    longitudes = np.concatenate([frame[sl] for sl in slices])
    if not np.all(np.diff(longitudes) > 0):
        raise ValueError("source longitudes not increasing across the box")
    return slices, longitudes


def read_columns(field, prefix, slices):
    """field[(*prefix, column run)] for each run, joined along the last (longitude) axis."""
    return np.concatenate([np.asarray(field[(*prefix, sl)]) for sl in slices], axis=-1)


def hours_since_1900(variable):
    units = variable.attrs["units"]
    units = units.decode() if isinstance(units, bytes) else units
    if units != "hours since 1900-01-01 00:00:00":
        raise ValueError(f"unexpected NCAR time units {units}")
    return pd.DatetimeIndex(pd.Timestamp("1900-01-01") + pd.to_timedelta(variable[:], unit="h"))


# ------------------------------------------------------------------ one variable, one month

def fetch_variable(task):
    """Download one variable for one month on the cutout grid; saved as <folder>/<variable>.nc."""
    variable, start, end, x, y, items, folder = task
    target = Path(folder) / f"{variable}.nc"
    if target.exists():
        return variable
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    product, _, name = VARIABLES[variable]
    pieces = []
    for item in items:
        with RemoteFile(item) as remote, h5netcdf.File(remote, "r") as data:
            lat_all, lon_all = data.variables["latitude"][:], data.variables["longitude"][:]
            ys = index_range(lat_all, min(y), max(y))
            xs, lon_box = column_runs(lon_all, x)          # NCAR longitudes run 0..360; this is the box's frame
            field = data.variables[name]
            space = {"y": lat_all[ys], "x": lon_box}
            if product == STATIC:
                piece = xr.DataArray(read_columns(field, (0, ys), xs), dims=("y", "x"), coords=space)
            elif product == ACCUMULATED:
                # 12 hourly forecast steps from each 06/18 UTC start; step h is the hour ending at start + h
                starts = hours_since_1900(data.variables["forecast_initial_time"])
                use = np.flatnonzero((starts < end) & (starts + pd.Timedelta(hours=12) >= start))
                if not len(use):
                    continue
                rows = slice(int(use[0]), int(use[-1]) + 1)
                steps = data.variables["forecast_hour"][:]
                if not np.array_equal(steps, np.arange(1, 13)):
                    raise ValueError("expected forecast steps 1..12")
                values = read_columns(field, (rows, slice(None), ys), xs).astype("float64")
                times = pd.DatetimeIndex((starts[rows].values[:, None] + steps[None, :] * np.timedelta64(1, "h")).ravel())
                keep = (times >= start) & (times < end)
                piece = xr.DataArray(values.reshape(-1, *values.shape[2:])[keep], dims=("time", "y", "x"),
                                     coords={"time": times[keep], **space})
            else:
                times = hours_since_1900(data.variables["time"])
                use = np.flatnonzero((times >= start) & (times < end))
                if not len(use):
                    continue
                rows = slice(int(use[0]), int(use[-1]) + 1)
                piece = xr.DataArray(read_columns(field, (rows, ys), xs), dims=("time", "y", "x"),
                                     coords={"time": times[rows], **space})
            if not np.isfinite(piece.values).all() or np.any(np.abs(piece.values) > 1e18):
                raise ValueError(f"missing or fill values in NCAR {variable}")
            units = field.attrs["units"]
            piece.attrs["units"] = units.decode() if isinstance(units, bytes) else str(units)
            pieces.append(piece)
    if not pieces:
        raise ValueError(f"no hours of {variable} in {start:%Y-%m}")
    array = pieces[0] if product == STATIC else xr.concat(pieces, dim="time").sortby("time")
    if product != STATIC and not array.indexes["time"].equals(pd.date_range(start, end, freq="h", inclusive="left")):
        raise ValueError(f"missing or duplicate hours of {variable} in {start:%Y-%m}")
    array = array.sortby("y").interp(x=np.asarray(x, dtype=float), y=y, method="linear", assume_sorted=True).assign_coords(x=x)
    array = array.transpose(*(("y", "x") if product == STATIC else ("time", "y", "x"))).rename(variable)
    if not np.isfinite(array.values).all():
        raise ValueError(f"interpolation outside the source grid: {variable}")
    partial = target.with_suffix(".partial.nc")
    array.to_dataset().to_netcdf(partial, engine="h5netcdf", encoding={variable: {"zlib": True, "complevel": 1}})
    partial.replace(target)
    return variable


def atlite_features(raw):
    """Turn the raw ERA5 variables into atlite's cutout features with atlite's own code
    (its download step is replaced by handing it these arrays)."""
    from unittest.mock import patch
    from atlite.datasets import era5
    data = raw.rename({"time": "valid_time", "x": "longitude", "y": "latitude"})
    cds_names = {"10m_u_component_of_wind": "u10", "10m_v_component_of_wind": "v10",
                 "100m_u_component_of_wind": "u100", "100m_v_component_of_wind": "v100",
                 "forecast_surface_roughness": "fsr", "surface_net_solar_radiation": "ssr",
                 "surface_solar_radiation_downwards": "ssrd", "toa_incident_solar_radiation": "tisr",
                 "total_sky_direct_solar_radiation_at_surface": "fdir", "2m_temperature": "t2m",
                 "soil_temperature_level_4": "stl4", "2m_dewpoint_temperature": "d2m", "runoff": "ro",
                 "geopotential": "z"}

    def retrieve(variable, **_):
        names = [variable] if isinstance(variable, str) else variable
        selected = data[[cds_names[n] for n in names]].copy()
        if "valid_time" not in selected.coords:                       # static height
            selected = selected.expand_dims(valid_time=data.valid_time.values[:1])
        return selected

    parts = []
    with patch.object(era5, "retrieve_data", retrieve):
        for feature in era5.features:
            part = getattr(era5, f"get_data_{feature}")({})
            sanitize = getattr(era5, f"sanitize_{feature}", None)
            part = sanitize(part) if sanitize else part
            for name in part.data_vars:
                part[name].attrs.update(module="era5", feature=feature)
            parts.append(part)
    cutout = xr.merge(parts)
    cutout.attrs.update(module="era5", prepared_features=list(era5.features), download_source="NCAR public S3 ERA5",
                        regridding="bilinear from 0.25 degree")
    return cutout


def download_month(x, y, year, month, folder, name, workers=2):
    """One month's cutout, <folder>/<name>-<year>-era5-<MM>.nc (skipped if already there)."""
    from atlite.gis import get_coords
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{name}-{year}-era5-{month:02d}.nc"
    if target.exists():
        return target
    start = pd.Timestamp(year=year, month=month, day=1)
    end = start + pd.offsets.MonthBegin(1)
    resolution = 0.3
    grid = get_coords(slice(*x), slice(*y), slice(str(start), str(end - pd.Timedelta(hours=1))),
                      dx=resolution, dy=resolution)
    raw_folder = folder / "raw"
    raw_folder.mkdir(exist_ok=True)
    tasks = [(v, str(start), str(end), grid["x"].values.tolist(), grid["y"].values.tolist(),
              files_for(v, start, end, folder / "catalogues"), str(raw_folder)) for v in VARIABLES]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for variable in pool.map(fetch_variable, tasks):
            log.info("%s %d-%02d: %s done", name, year, month, variable)
    raw = xr.merge([xr.load_dataset(raw_folder / f"{v}.nc") for v in VARIABLES])
    cutout = atlite_features(raw)
    cutout.attrs.update(dx=resolution, dy=resolution)
    if not all(np.isfinite(cutout[v].values).all() for v in cutout.data_vars):
        raise ValueError(f"non-finite values in {target}")
    partial = target.with_suffix(".partial.nc")
    cutout.to_netcdf(partial, engine="h5netcdf", encoding={v: {"zlib": True, "complevel": 4} for v in cutout.data_vars})
    partial.replace(target)
    shutil.rmtree(raw_folder)                         # the month file now holds everything
    return target


# ------------------------------------------------------------------ the year

def check_cutout(path, x, y, year, resolution=0.3):
    """Every hour of the year, every atlite ERA5 variable, and the requested grid."""
    from atlite.datasets.era5 import features
    with xr.open_dataset(path) as cutout:
        if not cutout.indexes["time"].equals(pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq="h",
                                                             inclusive="left")):
            raise ValueError(f"{path}: not every hour of {year}")
        missing = {v for names in features.values() for v in names} - set(cutout.data_vars)
        if missing:
            raise ValueError(f"{path}: missing {sorted(missing)}")
        for axis, (low, high) in [("x", x), ("y", y)]:
            values = cutout[axis].values
            if (not np.allclose(np.diff(values), resolution) or abs(values[0] - low) > resolution + 1e-5
                    or abs(values[-1] - high) > resolution + 1e-5):
                raise ValueError(f"{path}: wrong {axis} grid")


def join_months(months, target, hours_per_chunk=24, complevel=1):
    """Join monthly cutouts into one file. Height (no time axis) is taken from the first.

    Every time-varying variable is stored in chunks of `hours_per_chunk` hours (a day divides every
    month), so each month's block fills whole chunks once. Without explicit chunks netCDF picks its
    own, month blocks land in chunks already written, and HDF5 rereads and recompresses them: the
    China 2019 join had written 10.6 of ~16 GB after 11 hours (2020's took ~4 h in all)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with xr.open_mfdataset(months, combine="nested", concat_dim="time", data_vars="minimal", coords="minimal",
                           compat="override", combine_attrs="override") as joined:
        joined = joined.chunk({"time": hours_per_chunk})
        encoding = {}
        for name, variable in joined.variables.items():
            variable.encoding = {}                    # the months' own chunk sizes need not fit the year
            if name in joined.data_vars:
                sizes = tuple(hours_per_chunk if d == "time" else joined.sizes[d] for d in variable.dims)
                encoding[name] = {"zlib": True, "complevel": complevel, "chunksizes": sizes}
        joined.to_netcdf(target, encoding=encoding)
    return target


def download_year(x, y, year, folder, name, workers=2, keep_months=False, progress=None):
    """The year's cutout, <folder>/cutouts/<name>-<year>-era5.nc. Returns its path and hash."""
    folder = Path(folder)
    target = folder / "cutouts" / f"{name}-{year}-era5.nc"
    months = []
    for month in range(1, 13):
        if progress:
            progress(month)
        months.append(download_month(x, y, year, month, folder / "ncar_months" / f"{year}-{month:02d}", name, workers))
    partial = join_months(months, target.with_suffix(".partial.nc"))
    check_cutout(partial, x, y, year)
    partial.replace(target)
    if not keep_months:
        for month_file in months:
            month_file.unlink()
    return {"path": str(target), "sha256": digest(target)}
