"""Runner gating, manifests and staleness; source snapshots; CLI flow; report/release."""

import json

import pytest

from cgd.types import CheckResult, StageResult
from conftest import FIXTURES, record, write_profile


def fake_stage(monkeypatch, name, status="pass", check_id="C-GR-03", outputs=None):
    """Replace a stage's run() by one returning a single check of the given status."""
    import importlib

    module = importlib.import_module(f"cgd.{name}")

    def run(profile, year, paths, **_):
        out = paths.stage(name) / "artifact.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(f"{name} {year}")
        check = CheckResult(check_id, status, 1.0, 1.0, "t", f"{check_id} {status}", ["D-GR-01"])
        return StageResult(outputs=outputs or {"artifact": out}, summary={"value": 1.0}, checks=[check])

    monkeypatch.setattr(module, "run", run)


def test_stage_runs_record_results_and_gate_on_failures(env, monkeypatch):
    from cgd import decisions, runner

    paths = write_profile(env)
    fake_stage(monkeypatch, "weather")
    code, out = runner.run_stage(env, "BRA", 2020, "weather")
    assert code == 0 and out["status"] == "complete" and out["checks"] == {"C-GR-03": "pass"}
    stage = paths.for_year(2020).stage("weather")
    manifest = json.loads((stage / "manifest.json").read_text())
    assert manifest["outputs"]["artifact"]["sha256"] and manifest["profile_hash"]
    assert json.loads((paths.for_year(2020).year_dir / "checks.json").read_text())["weather"]

    code, out = runner.run_stage(env, "BRA", 2020, "demand")  # grid not run yet
    assert code == 1 and out["status"] == "blocked" and "grid is not complete" in out["blockers"][0]

    fake_stage(monkeypatch, "grid", status="fail")
    code, out = runner.run_stage(env, "BRA", 2020, "grid")
    assert code == 2 and out["open_failures"] == ["C-GR-03"]
    fake_stage(monkeypatch, "demand")
    code, out = runner.run_stage(env, "BRA", 2020, "demand")
    assert code == 1 and "C-GR-03 failed" in " ".join(out["blockers"])

    waiver = record(rid="W-1", kind="waiver", answers=["C-GR-03"], years=[2020])
    waiver.pop("choice")
    decisions.store(paths, waiver)
    assert runner.run_stage(env, "BRA", 2020, "demand")[0] == 1  # unapproved waiver: still blocked
    decisions.approve(paths, "W-1", "a human")
    assert runner.run_stage(env, "BRA", 2020, "demand")[0] == 0


def test_other_years_wait_for_the_anchor(env, monkeypatch):
    from cgd import runner

    write_profile(env)
    fake_stage(monkeypatch, "weather")
    fake_stage(monkeypatch, "grid")
    runner.run_stage(env, "BRA", 2021, "weather")
    code, out = runner.run_stage(env, "BRA", 2021, "grid")
    assert code == 1 and "anchor year 2020" in out["blockers"][0]
    runner.run_stage(env, "BRA", 2020, "weather")
    runner.run_stage(env, "BRA", 2020, "grid")
    assert runner.run_stage(env, "BRA", 2021, "grid")[0] == 0


def test_missing_survey_blocks(env, monkeypatch):
    from cgd import runner

    paths = write_profile(env)
    paths.profile.write_text(paths.profile.read_text().replace("derived:", "derived: {}\nold_derived:"))
    import yaml

    data = yaml.safe_load(paths.profile.read_text())
    data.pop("old_derived")
    paths.profile.write_text(yaml.safe_dump(data))
    fake_stage(monkeypatch, "weather")
    code, out = runner.run_stage(env, "BRA", 2020, "weather")
    assert code == 1 and "cgd survey" in out["blockers"][0]


def test_staleness_after_profile_change(env, monkeypatch):
    from cgd import decisions, runner
    from cgd.profile import load_profile, save_profile

    paths = write_profile(env)
    fake_stage(monkeypatch, "weather")
    runner.run_stage(env, "BRA", 2020, "weather")
    profile = load_profile(paths.profile)
    assert runner.stale(paths.for_year(2020), profile, "weather") == []
    profile = decisions.apply(profile, record())
    decisions.store(paths, record())
    save_profile(profile)
    assert runner.stale(paths.for_year(2020), load_profile(paths.profile), "weather") == [
        "profile changed since it ran"
    ]


def test_build_stops_at_until(env, monkeypatch):
    from cgd import runner

    write_profile(env)
    for stage in ["weather", "grid", "demand", "plants"]:
        fake_stage(monkeypatch, stage)
    runner.run_stage(env, "BRA", 2020, "weather")
    code, out = runner.run_build(env, "BRA", 2020, until="demand")
    assert code == 0 and [s["stage"] for s in out["stages"]] == ["grid", "demand"]
    code, out = runner.run_build(env, "BRA", 2020, until="plants")  # resumes where it stopped
    assert [s["stage"] for s in out["stages"]] == ["plants"]


def test_snapshots_pin_and_never_update_silently(env, tmp_path):
    from cgd import sources

    first = sources.snapshot_files(env, "ember_yearly", "global", [("y.csv", FIXTURES / "ember_yearly_sample.csv")])
    assert sources.path_of("ember_yearly").read_bytes() == (FIXTURES / "ember_yearly_sample.csv").read_bytes()
    again = sources.snapshot_files(env, "ember_yearly", "global", [("y.csv", FIXTURES / "ember_yearly_sample.csv")])
    assert again is not None and len(sources.read_lock()["ember_yearly"]["global"]) == 1  # same bytes: one entry
    new_file = tmp_path / "y2.csv"
    new_file.write_text("changed")
    assert sources.fetch(env, "ember_yearly") == sources.current("ember_yearly")  # kept, no download
    sources.snapshot_files(env, "ember_yearly", "global", [("y.csv", new_file)])
    entries = sources.read_lock()["ember_yearly"]["global"]
    assert len(entries) == 2 and [e["current"] for e in entries] == [False, True]
    sources.path_of("ember_yearly").chmod(0o644)
    sources.path_of("ember_yearly").write_text("tampered")
    with pytest.raises(sources.SourceError, match="changed on disk"):
        sources.path_of("ember_yearly")
    assert first["files"][0]["sha256"] != entries[-1]["files"][0]["sha256"]


def test_local_and_workspace_fetch_and_link(env, tmp_path):
    from cgd import sources

    work = tmp_path / "ws"
    (work / "data/gadm/gadm41_BRA").mkdir(parents=True)
    (work / "data/gadm/gadm41_BRA/gadm41_BRA.gpkg").write_text("shapes")
    entry = sources.fetch(env, "gadm", "BRA", workspace=work, context={"iso3": "BRA"})
    assert entry["files"][0]["name"] == "data/gadm/gadm41_BRA/gadm41_BRA.gpkg"
    other = tmp_path / "ws2"
    assert sources.link_into("gadm", "BRA", other)
    assert (other / "data/gadm/gadm41_BRA/gadm41_BRA.gpkg").read_text() == "shapes"
    with pytest.raises(sources.SourceError, match="not in the source registry"):
        sources.fetch(env, "made_up")


def test_references_from_ember_sample(ember):
    from cgd.references import References

    refs = References("IND")
    cap, year = refs.capacity(2023)
    assert year == 2023 and cap["Coal"] == pytest.approx(237.5)
    assert refs.demand_twh(2023) == pytest.approx(1933.582)
    assert refs.hydro_monthly_twh(2023).shape == (12,)
    assert 0.1 < refs.capacity_factor(2023, "Solar") < 0.3
    assert refs.national("peak_demand_gw", 2023) is None


def test_cli_flow(env, monkeypatch, tmp_path, capsys):
    from cgd import cli

    monkeypatch.setenv("CGD_OUT", str(env.out))
    monkeypatch.setenv("CGD_COUNTRIES", str(env.countries))
    monkeypatch.setenv("CGD_SNAPSHOTS", str(env.snapshots))
    assert cli.main(["new", "THA", "--years", "2020-2021", "--iso2", "TH", "--name", "Thailand"]) == 0
    assert cli.main(["validate", "THA"]) == 0
    rec = record(iso3="THA", rid="D-GR-01", choice={"grid.nodes": 80})
    (tmp_path / "rec.json").write_text(json.dumps(rec))
    capsys.readouterr()
    assert cli.main(["decide", "THA", str(tmp_path / "rec.json")]) == 0
    assert "80" in (env.countries / "THA/profile.yaml").read_text()
    assert cli.main(["validate", "THA", "--strict"]) == 1  # not approved yet
    assert cli.main(["approve", "THA", "D-GR-01", "--by", "a human"]) == 0
    assert cli.main(["validate", "THA", "--strict"]) == 0
    assert cli.main(["accept", "THA", "--checks", "C-DM-02", "--reason", "no published peak"]) == 0
    bad = record(iso3="THA", rid="D-GR-01", choice={"grid.nodes": 99999})
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    assert cli.main(["decide", "THA", str(tmp_path / "bad.json")]) == 1
    assert cli.main(["log", "THA", "Ran the survey."]) == 0
    assert "Ran the survey." in (env.countries / "THA/LOG.md").read_text()
    assert (
        cli.main(
            ["propose", "THA", "--title", "Custom weights", "--problem", "p", "--evidence", "e", "--suggestion", "s"]
        )
        == 0
    )


def test_report_and_release_refusal(env, ember, monkeypatch):
    from cgd import release, report, runner

    write_profile(env)
    for stage in ["weather", "grid"]:
        fake_stage(monkeypatch, stage, status="warn", check_id="C-DM-02")
        runner.run_stage(env, "BRA", 2020, stage)
    out = report.run(env, "BRA")
    methods = (env.out / "BRA/report/methods.md").read_text()
    assert out["open_items"] == 2 and "## Decisions" in methods and "D-PL-04" in methods
    assert (
        "Ember yearly" in (env.out / "BRA/report/references.bib").read_text()
        or "ember_yearly" in (env.out / "BRA/report/references.bib").read_text()
    )
    assert (env.out / "BRA/report/CITATION.cff").exists() and not out["citation_ready"]
    code, result = release.run(env, "BRA", "v1", "a human")
    assert code == 1 and any("not answered" in p for p in result["problems"])
    assert any("citation.yaml" in p for p in result["problems"])


def test_pin_inputs_verifies_and_never_writes_into_shared_folders(env, tmp_path):
    from cgd import pypsa_earth, sources
    from cgd.profile import load_profile
    from cgd.types import Paths

    profile = load_profile(write_profile(env).profile)
    paths = Paths(env, "BRA", 2020)
    good = tmp_path / "IRENA_Statistics_Extract_2025H2.xlsx"
    good.write_text("pinned irena")
    sources.snapshot_files(env, "irena_statistics", "global", [(good.name, good)])
    private = paths.work / "data" / good.name  # a stale private copy from the checkout
    private.parent.mkdir(parents=True)
    private.write_text("checkout copy")
    pypsa_earth.pin_inputs(paths, profile)
    assert private.is_symlink() and private.read_text() == "pinned irena"
    shared = tmp_path / "shared_demand"  # a folder linked from the checkout
    shared.mkdir()
    (shared / "forecasts_on_historical_period.parquet").write_text("other version")
    (paths.work / "data/demand").symlink_to(shared)
    dc = tmp_path / "forecasts_on_historical_period.parquet"
    dc.write_text("pinned demandcast")
    sources.snapshot_files(env, "demandcast", "global", [(dc.name, dc)])
    with pytest.raises(sources.SourceError, match="shared with the PyPSA-Earth checkout"):
        pypsa_earth.pin_inputs(paths, profile)
    assert (shared / dc.name).read_text() == "other version"  # the checkout was not touched
    (shared / dc.name).write_text("pinned demandcast")
    assert "demandcast" in pypsa_earth.pin_inputs(paths, profile)  # same bytes: verified in place


def test_pypsa_earth_checkout_must_be_the_pinned_commit_unmodified(tmp_path, monkeypatch):
    import subprocess

    from cgd import pypsa_earth

    repo, commit = pypsa_earth.pinned_commit()
    assert repo.endswith("pypsa-earth.git") and len(commit) == 40
    git = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, text=True).stdout
    git("init", "-q")
    (tmp_path / "Snakefile").write_text("rule all:\n")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
    head = git("rev-parse", "HEAD").strip()
    with pytest.raises(RuntimeError, match="not the pinned"):
        pypsa_earth.check_checkout(tmp_path)
    monkeypatch.setattr(pypsa_earth, "pinned_commit", lambda: (repo, head))
    assert pypsa_earth.check_checkout(tmp_path) == head
    (tmp_path / "Snakefile").write_text("rule all:\n    pass\n")  # a self-maintained change
    with pytest.raises(RuntimeError, match="local changes"):
        pypsa_earth.check_checkout(tmp_path)
    with pytest.raises(RuntimeError, match="not a PyPSA-Earth git checkout"):
        pypsa_earth.check_checkout(tmp_path / "missing")
