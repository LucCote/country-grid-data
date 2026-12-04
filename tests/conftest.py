"""Shared fixtures: a temporary site (outputs, snapshots, countries, source lock) and helpers."""

import importlib.util
import os
import sys
from pathlib import Path

import pytest

TOOLKIT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"
ORIGINAL = TOOLKIT.parent / "country_networks" / "country_network.py"
sys.path.insert(0, str(TOOLKIT))
# point GDAL and PROJ at the environment's data, as run_agent.py does
for var, sub in [("GDAL_DATA", "share/gdal"), ("PROJ_DATA", "share/proj"), ("PROJ_LIB", "share/proj")]:
    if (Path(sys.prefix) / sub).is_dir():
        os.environ.setdefault(var, str(Path(sys.prefix) / sub))


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Settings pointing everything at tmp_path, with a private source lock."""
    from cgd import sources
    from cgd.settings import Settings

    monkeypatch.setattr(sources, "LOCK", tmp_path / "lock.json")
    return Settings(
        out=tmp_path / "out",
        snapshots=tmp_path / "snap",
        countries=tmp_path / "countries",
        pypsa_earth=tmp_path / "pypsa-earth",
    )


@pytest.fixture
def ember(env):
    """The Ember sample files pinned as the current snapshots."""
    from cgd import sources

    sources.snapshot_files(env, "ember_yearly", "global", [("yearly.csv", FIXTURES / "ember_yearly_sample.csv")])
    sources.snapshot_files(env, "ember_monthly", "global", [("monthly.csv", FIXTURES / "ember_monthly_sample.csv")])
    return env


def write_profile(settings, iso3="BRA", iso2="BR", name="Brazil", years=(2020, 2021), **values):
    """A saved profile with derived defaults filled in; `values` maps dotted paths to values."""
    from cgd.profile import new_profile, save_profile, set_path
    from cgd.types import Paths

    profile = new_profile(iso3, iso2, name, list(years))
    profile.data["derived"] = {
        "weather.box": {"x": [-75, -28], "y": [-35, 6]},
        "renewables.carriers": ["solar", "onwind", "hydro"],
    }
    for path, value in values.items():
        set_path(profile.data, path.replace("__", "."), value)
    paths = Paths(settings, iso3)
    save_profile(profile, paths.profile)
    paths.decisions.mkdir(parents=True, exist_ok=True)
    return paths


def record(iso3="BRA", rid="D-GR-01", choice=None, **extra):
    """A minimal valid decision record."""
    base = {
        "id": rid,
        "kind": "decision",
        "country": iso3,
        "years": [2020, 2021],
        "question": "q?",
        "evidence": [{"check": "C-GR-03", "value": "29 of 200", "status": "fail"}],
        "options_considered": [{"option": "a", "chosen": True}],
        "choice": choice or {"grid.nodes": 200},
        "rationale": "because",
        "sources": ["s"],
        "made_by": "test",
        "approved_by": None,
        "recorded_utc": "2026-11-18T00:00:00+00:00",
    }
    base.update(extra)
    return base


@pytest.fixture(scope="session")
def original():
    """country_networks/country_network.py, the code this toolkit ports (for equivalence tests)."""
    if not ORIGINAL.exists():
        pytest.skip("country_networks/country_network.py not found")
    spec = importlib.util.spec_from_file_location("country_network_original", ORIGINAL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
