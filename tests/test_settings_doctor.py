"""Site settings resolution and `cgd doctor`."""

import pytest

from cgd.settings import load_settings


def test_defaults_are_site_neutral(monkeypatch, tmp_path):
    for var in ("CGD_SITE", "CGD_OUT", "CGD_SNAPSHOTS", "CGD_PYPSA_EARTH", "CGD_COUNTRIES"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("cgd.settings.TOOLKIT", tmp_path)  # no site.yaml there
    s = load_settings()
    assert s.out.name == "cgd_runs" and s.snapshots == s.out / "snapshots" and s.pypsa_earth == s.out / "pypsa-earth"
    assert s.source == "defaults"


def test_site_file_then_environment(monkeypatch, tmp_path):
    site = tmp_path / "site.yaml"
    site.write_text("out: /data/$USER/cgd\ncountries: ~/my-countries\n")
    monkeypatch.setenv("USER", "alice")
    monkeypatch.setenv("CGD_SITE", str(site))
    monkeypatch.delenv("CGD_OUT", raising=False)
    s = load_settings()
    assert str(s.out) == "/data/alice/cgd" and s.countries.name == "my-countries" and str(site) in s.source
    monkeypatch.setenv("CGD_OUT", str(tmp_path / "elsewhere"))
    s = load_settings()
    assert s.out == tmp_path / "elsewhere" and s.snapshots == tmp_path / "elsewhere" / "snapshots"


def test_site_file_errors(monkeypatch, tmp_path):
    monkeypatch.setenv("CGD_SITE", str(tmp_path / "missing.yaml"))
    with pytest.raises(FileNotFoundError):
        load_settings()
    bad = tmp_path / "bad.yaml"
    bad.write_text("outt: /x\n")
    with pytest.raises(ValueError, match="unknown setting 'outt'"):
        load_settings(bad)


def test_doctor_reports_problems_with_fixes(env):
    from cgd import doctor

    out = doctor.run(env)
    assert out["ready"] is False  # no PyPSA-Earth clone in tmp
    by_name = {c["check"]: c for c in out["checks"]}
    assert by_name["pypsa_earth"]["status"] == "fail" and "get_pypsa_earth.sh" in by_name["pypsa_earth"]["fix"]
    assert by_name["sources"]["status"] == "warn" and "cgd sources fetch" in by_name["sources"]["fix"]
    assert out["paths"]["skill"].endswith("skill/country-grid-data")
    assert all(p.endswith(".md") for p in out["paths"]["docs"].values())
