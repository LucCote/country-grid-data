"""Phase 1 acceptance: profiles validate, bounds hold, non-default values need records."""

import json

import pytest

from conftest import TOOLKIT, record, write_profile


def test_new_profile_is_valid_and_round_trips(env):
    from cgd.profile import load_profile

    paths = write_profile(env)
    profile = load_profile(paths.profile)
    assert profile.iso3 == "BRA" and profile.anchor == 2020
    assert profile.get("plants.duplicate_km") == 5.0
    assert profile.get("weather.box") == {"x": [-75, -28], "y": [-35, 6]}  # derived default
    assert profile.non_default() == {}
    again = load_profile(paths.profile)  # dump -> load is stable
    assert again.data == profile.data and again.hash() == profile.hash()


@pytest.mark.parametrize(
    "path,value,message",
    [
        ("grid.nodes", 1, "outside"),
        ("grid.line_s_max_pu", 1.4, "outside"),
        ("demand.gadm_level", 4, "not one of"),
        ("plants.relabel_bio", "yes", "true or false"),
        ("anchor_year", 2019, "not one of the years"),
        ("plants.outages", "derate_by_fuel", "forced_outage_rates"),
        ("thresholds", {"C-XX-99": {"warn": 1}}, "unknown check"),
        ("grid.cross_border", "ember_net_imports", "import_buses"),
    ],
)
def test_out_of_bounds_values_fail_validation(env, path, value, message):
    from cgd.profile import ProfileError, load_profile

    paths = write_profile(env)
    text = paths.profile.read_text()
    import yaml

    data = yaml.safe_load(text)
    node = data
    *parents, last = path.split(".")
    for key in parents:
        node = node[key]
    node[last] = value
    paths.profile.write_text(yaml.safe_dump(data))
    with pytest.raises(ProfileError, match=message):
        load_profile(paths.profile)


def test_unknown_setting_is_rejected(env):
    from cgd.profile import ProfileError, load_profile

    paths = write_profile(env)
    paths.profile.write_text(paths.profile.read_text().replace("  nodes: 50", "  nodes: 50\n  nodez: 3"))
    with pytest.raises(ProfileError, match="unknown setting grid.nodez"):
        load_profile(paths.profile)


def test_non_default_without_record_is_rejected(env):
    from cgd import runner

    write_profile(env, grid__nodes=200)
    with pytest.raises(runner.BlockedError, match="grid.nodes=200 differs from the default"):
        runner.context(env, "BRA")


def test_record_covers_value_and_strict_needs_approval(env):
    from cgd import decisions, runner

    paths = write_profile(env, grid__nodes=200, decisions=["D-GR-01"])
    decisions.store(paths, record())
    runner.context(env, "BRA")  # recorded: may run
    with pytest.raises(runner.BlockedError, match="no approved decision record"):
        runner.context(env, "BRA", strict=True)  # replay/release need approval
    decisions.approve(paths, "D-GR-01", "a human")
    runner.context(env, "BRA", strict=True)


def test_record_value_must_match_profile(env):
    from cgd import decisions, runner

    paths = write_profile(env, grid__nodes=150, decisions=["D-GR-01"])
    decisions.store(paths, record())
    with pytest.raises(runner.BlockedError, match="its decision record chose 200"):
        runner.context(env, "BRA")


def test_apply_changes_profile_and_lists_record(env):
    from cgd import decisions
    from cgd.profile import load_profile

    paths = write_profile(env)
    profile = decisions.apply(load_profile(paths.profile), record())
    assert profile.get("grid.nodes") == 200 and profile.data["decisions"] == ["D-GR-01"]
    with pytest.raises(Exception, match="invalid"):
        decisions.apply(profile, record(choice={"grid.nodes": 50000}))


def test_record_validation(env):
    from cgd import decisions

    assert decisions.validate_record(record(), "BRA") == []
    bad = record(choice={"plants.duplicate_km": 3.0})  # field of another decision
    assert any("belongs to D-PL-04" for p in decisions.validate_record(bad, "BRA"))
    assert any("unknown decision" for p in decisions.validate_record(record(rid="D-ZZ-01"), "BRA"))
    assert any("is not BRA" for p in decisions.validate_record(record(iso3="IND"), "BRA"))
    acceptance = record(rid="A-1", kind="acceptance", choice=None, answers=["C-DM-02"])
    acceptance.pop("choice")
    assert decisions.validate_record(acceptance, "BRA") == []


def test_answers_warn_and_waiver_rules():
    from cgd import decisions

    warn = {"id": "C-DM-02", "status": "warn"}
    fail = {"id": "C-PL-01", "status": "fail"}
    accept = {"id": "A", "kind": "acceptance", "answers": ["C-DM-02"], "years": [2020]}
    waiver = {"id": "W", "kind": "waiver", "answers": ["C-PL-01"], "years": [], "approved_by": None}
    assert decisions.answer_for(warn, 2020, [accept]) and not decisions.answer_for(warn, 2021, [accept])
    assert decisions.answer_for(fail, 2020, [accept, waiver]) is None  # unapproved waiver
    waiver["approved_by"] = "a human"
    assert decisions.answer_for(fail, 2020, [waiver])["id"] == "W"
    fails, warns = decisions.open_items([warn, fail, {"id": "C-X", "status": "pass"}], 2021, [waiver])
    assert [c["id"] for c in fails] == [] and [c["id"] for c in warns] == ["C-DM-02"]


def test_catalogue_matches_decisions_md_and_schema():
    from cgd.decisions import catalogue
    from cgd.profile import SCHEMA

    cat = catalogue()
    text = (TOOLKIT / "docs" / "decisions.md").read_text()
    assert len(cat) == text.count("| D-") and "D-PL-07" in cat
    assert {f.decision for f in SCHEMA if f.decision} <= set(cat)


def test_template_record_is_valid():
    from cgd import decisions

    rec = json.loads((TOOLKIT / "templates/decision_record.example.json").read_text())
    assert decisions.validate_record(rec, "IND") == []


def test_example_profile_template_loads(tmp_path):
    import yaml

    from cgd.profile import load_profile

    data = yaml.safe_load((TOOLKIT / "templates/country_profile.example.yaml").read_text())
    data.setdefault("derived", {})["renewables.carriers"] = ["solar", "onwind", "hydro"]
    (tmp_path / "p.yaml").write_text(yaml.safe_dump(data))
    profile = load_profile(tmp_path / "p.yaml")
    assert profile.get("grid.nodes") == 50
