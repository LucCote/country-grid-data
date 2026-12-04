"""Equivalence with the original scripts on the outputs of their 2026-11-15 build.

Runs only where those outputs exist (set CGD_REGRESSION_OUT to their folder), on a machine
with enough memory for the converter-merge network; skipped anywhere else.
  1. plant cleanup of India 2020's raw plant list == the original code's
  2. converter merge of China 2020's simplified network == the original code's
  3. two months of NCAR weather for a small box == the existing India 2021 cutout
"""

import os
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from conftest import write_profile

# outputs of the 2026-11-15 country_networks build; set CGD_REGRESSION_OUT to run these tests
OUT = Path(os.environ.get("CGD_REGRESSION_OUT", "/nonexistent"))
pytestmark = pytest.mark.skipif(not OUT.exists(), reason="set CGD_REGRESSION_OUT to the 2026-11-15 build's outputs")


def test_india_2020_plant_cleanup(env, original, tmp_path):
    from cgd import plants, sources
    from cgd.profile import load_profile
    from cgd.references import References

    raw = OUT / "workspaces/india-2020/resources/india-2020/powerplants_raw.csv"
    sources.snapshot_files(env, "ember_yearly", "global", [("y.csv", OUT / "reference/ember_yearly_global.csv")])
    shutil.copy(raw, tmp_path / "powerplants.csv")
    original.clean_powerplants(tmp_path / "powerplants.csv", "IND", 2020, OUT, tmp_path / "record.json")
    profile = load_profile(write_profile(env, "IND", "IN", "India").profile)
    frame = pd.read_csv(raw, index_col=0)
    plants.clean(frame, profile, plants.reference_capacity(profile, References("IND"), 2020)[0])
    frame.to_csv(tmp_path / "new.csv")
    pd.testing.assert_frame_equal(
        pd.read_csv(tmp_path / "powerplants.csv", index_col=0), pd.read_csv(tmp_path / "new.csv", index_col=0)
    )


def test_china_2020_converter_merge(original, tmp_path):
    import pypsa

    from cgd.grid import merge_converter_buses

    source = OUT / "test_20261116/ws"
    if not source.exists():
        pytest.skip("China 2020 test workspace not available")
    for tag in ["old", "new"]:
        shutil.copytree(source, tmp_path / tag)
    original.merge_converter_buses(tmp_path / "old", "china-2020")
    merge_converter_buses(tmp_path / "new", "china-2020")
    a, b = (pypsa.Network(tmp_path / t / "networks/china-2020/elec_s.nc") for t in ["old", "new"])
    assert a.buses.index.equals(b.buses.index)
    for comp in ["generators", "storage_units", "lines", "links"]:
        assert getattr(a, comp).index.equals(getattr(b, comp).index), comp


def test_india_2021_weather(tmp_path):
    import xarray as xr

    from cgd import ncar_era5 as era5

    x, y = (80.2, 81.1), (20.0, 20.9)
    months = [era5.download_month(x, y, 2021, m, tmp_path / f"2021-{m:02d}", "india", 2) for m in (1, 2)]
    joined = xr.open_dataset(era5.join_months(months, tmp_path / "joined.nc"))
    ref = xr.open_dataset(OUT / "weather/india/cutouts/india-2021-era5.nc")
    ref = ref.sel(x=joined.x, y=joined.y, method="nearest").sel(time=joined.time)
    worst = {v: float(np.nanmax(np.abs(joined[v].values - ref[v].values))) for v in ref.data_vars if v in joined}
    assert all(v < 1e-6 for v in worst.values()), worst
