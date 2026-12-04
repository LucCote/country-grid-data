"""run_agent.py's guards (no model calls) and full-resolution profiles."""

import importlib.util
import json

import pytest

from conftest import TOOLKIT, write_profile

spec = importlib.util.spec_from_file_location("run_agent", TOOLKIT / "run_agent.py")
run_agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_agent)


def test_last_json_skips_snakemake_output():
    text = 'WORKFLOW snakemake ...\n{\nnot json\n[rule]\n{\n "stage": "plants",\n "status": "complete"\n}\n'
    assert run_agent.last_json(text) == {"stage": "plants", "status": "complete"}
    assert run_agent.last_json("no summary here") is None


def test_tool_inputs_are_validated():
    assert run_agent.invalid_input("cgd", {"args": ["status", "BRA"]}) is None
    assert "missing" in run_agent.invalid_input("read_file", {"path": "x"})
    assert "unknown" in run_agent.invalid_input("ask_human", {"question": "q", "extra": 1})
    assert "wrong type" in run_agent.invalid_input("read_file", {"path": "x", "start_line": "1", "max_lines": 5})
    assert "strings only" in run_agent.invalid_input("cgd", {"args": ["status", 3]})


def tools(tmp_path):
    cfg = {"paths": {"out": str(tmp_path / "out"), "countries": str(tmp_path / "countries")}, "human": {"name": "t"}}

    class FakeToolkit:
        calls = tmp_path / "agent" / "calls"

        def run(self, args, echo=True):
            raise AssertionError(f"should not run cgd {args}")

    return run_agent.Tools(cfg, "BRA", FakeToolkit(), unattended=True, model="m")


def test_forbidden_commands_and_files(tmp_path):
    t = tools(tmp_path)
    for args in (
        ["replay", "BRA", "--root", "/tmp/x", "--run"],
        ["approve", "BRA", "D-GR-01", "--by", "me"],
        ["release", "BRA"],
        ["decide", "BRA", "x.json"],
        [],
    ):
        text, error = t.call("cgd", {"args": args})
        assert error and "Not allowed" in text
    text, error = t.call("cgd", {"args": ["sources", "fetch", "ember_yearly", "--update"]})
    assert error and "did not allow" in text  # unattended: no human to agree
    text, error = t.call("read_file", {"path": "/etc/hostname", "start_line": 1, "max_lines": 5})
    assert error and "Outside" in text
    text, error = t.call("read_file", {"path": "README.md", "start_line": 1, "max_lines": 3})
    assert not error and "lines 1-3" in text
    (tmp_path / "out/BRA").mkdir(parents=True)
    (tmp_path / "out/BRA/network.nc").write_text("x")
    text, error = t.call("read_file", {"path": str(tmp_path / "out/BRA/network.nc"), "start_line": 1, "max_lines": 5})
    assert error and "Binary" in text


def test_unattended_approval_is_refused(tmp_path):
    t = tools(tmp_path)
    (tmp_path / "countries/BRA/decisions").mkdir(parents=True)
    (tmp_path / "countries/BRA/decisions/W-1.json").write_text(json.dumps({"id": "W-1"}))
    text, error = t.call("request_approval", {"record_id": "W-1", "summary": "waive C-DS-02"})
    assert "Not approved" in text
    text, error = t.call("request_approval", {"record_id": "W-9", "summary": "missing"})
    assert error


def test_full_resolution_profile(env):
    from cgd.profile import ProfileError, load_profile
    from cgd.survey import size

    paths = write_profile(env, grid__nodes="all")
    assert load_profile(paths.profile).get("grid.nodes") == "all"
    assert size(100, "all")["build"]["mem"] == "96G"
    paths.profile.write_text(paths.profile.read_text().replace("nodes: all", "nodes: every"))
    with pytest.raises(ProfileError, match="grid.nodes"):
        load_profile(paths.profile)


def test_system_prompt_is_the_skill_plus_local_rules():
    prompt = run_agent.system_prompt()
    assert prompt.startswith("# Building a country with cgd")  # front matter stripped
    assert "skill/country-grid-data/references/workflow.md" in prompt
    assert "doctor" in run_agent.ALLOWED and "approve" not in run_agent.ALLOWED
