#!/usr/bin/env python3
"""Build one country's network locally, with an LLM agent driving the cgd tools.

    python run_agent.py India                      # full resolution, 2020-2025
    python run_agent.py "South Africa" --buses 50 --years 2020-2022
    python run_agent.py IND --resume               # continue an interrupted session

The agent follows the country-grid-data skill (skill/country-grid-data/): it runs the stages
locally (`cgd build`, `cgd <stage>`), reads every check, answers it with a decision record or
an acceptance, and narrates in countries/<ISO3>/LOG.md. It cannot edit code, approve records
or release: approvals happen here, at the console, when it asks (or never, with --unattended).

Needs: the `anthropic` package for the Python that runs this script; a clean PyPSA-Earth
clone with its environment (./get_pypsa_earth.sh), whose Python runs the toolkit; and
agent_config.toml (copy agent_config.example.toml) with the API endpoint and key.
Everything the session does is saved after each step in <out>/<ISO3>/agent/.
"""

import argparse
import getpass
import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import tomllib

HERE = Path(__file__).resolve().parent
SKILL = HERE / "skill" / "country-grid-data"
DEFAULT_OUT = Path.home() / "cgd_runs"  # as cgd's own default (cgd/settings.py)
ALLOWED = {
    "doctor",
    "validate",
    "sources",
    "survey",
    "status",
    "checks",
    "build",
    "weather",
    "grid",
    "demand",
    "plants",
    "network",
    "renewables",
    "hydro",
    "assemble",
    "dispatch",
    "accept",
    "propose",
    "log",
    "report",
}
MAX_RESULT_CHARS = 40_000
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def stamp():
    """The current UTC time, to the second."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ configuration


def load_config(path):
    """The TOML config, with ~ expanded and the API key resolved."""
    path = Path(path)
    if not path.exists():
        sys.exit(f"No config at {path}: copy agent_config.example.toml to it and fill in [llm] and [paths]")
    if path.stat().st_mode & (stat.S_IRGRP | stat.S_IROTH):
        print(f"warning: {path} is readable by other users; it may hold an API key (chmod 600 {path})")
    cfg = tomllib.loads(path.read_text())
    llm, paths = cfg.setdefault("llm", {}), cfg.setdefault("paths", {})
    llm["api_key"] = llm.get("api_key") or os.getenv(llm.get("api_key_env") or "ANTHROPIC_API_KEY", "")
    if not llm["api_key"]:
        sys.exit(f"No API key: set [llm] api_key in {path} or export {llm.get('api_key_env', 'ANTHROPIC_API_KEY')}")
    paths["out"] = paths.get("out") or str(DEFAULT_OUT)
    paths["pypsa_earth"] = paths.get("pypsa_earth") or str(Path(paths["out"]).expanduser() / "pypsa-earth")
    for key in ("out", "snapshots", "pypsa_earth", "countries", "python"):
        if paths.get(key):
            paths[key] = str(Path(os.path.expandvars(paths[key])).expanduser())
    cfg.setdefault("human", {})["name"] = cfg["human"].get("name") or getpass.getuser()
    return cfg


def toolkit_env(cfg):
    """Environment for cgd subprocesses: site paths, and the environment's GDAL/PROJ data folders."""
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    for key, var in [
        ("out", "CGD_OUT"),
        ("snapshots", "CGD_SNAPSHOTS"),
        ("pypsa_earth", "CGD_PYPSA_EARTH"),
        ("countries", "CGD_COUNTRIES"),
    ]:
        if cfg["paths"].get(key):
            env[var] = cfg["paths"][key]
    prefix = Path(cgd_python(cfg)).parent.parent
    env.setdefault("GDAL_DATA", str(prefix / "share/gdal"))
    env.setdefault("PROJ_DATA", str(prefix / "share/proj"))
    return env


def countries_dir(cfg):
    """The folder of country profiles and records."""
    return Path(cfg["paths"].get("countries") or HERE / "countries")


def cgd_python(cfg):
    """The Python that runs the toolkit (PyPSA-Earth's environment unless configured)."""
    return cfg["paths"].get("python") or str(Path(cfg["paths"]["pypsa_earth"]) / ".pixi/envs/default/bin/python")


def preflight(cfg):
    """Stop early, with the fix, if the machine is not ready."""
    try:
        import anthropic  # noqa: F401
    except ImportError:
        sys.exit("The anthropic package is missing for this Python: pip install anthropic")
    if not Path(cgd_python(cfg)).exists():
        sys.exit(
            f"No PyPSA-Earth environment at {cgd_python(cfg)}: run ./get_pypsa_earth.sh "
            f"{cfg['paths']['pypsa_earth']} (or set [paths] pypsa_earth)"
        )
    sys.path.insert(0, str(HERE))
    from cgd.pypsa_earth import check_checkout

    try:
        check_checkout(Path(cfg["paths"]["pypsa_earth"]))
    except RuntimeError as error:
        sys.exit(str(error))
    out = Path(cfg["paths"]["out"])
    out.mkdir(parents=True, exist_ok=True)
    if not os.access(out, os.W_OK):
        sys.exit(f"{out} is not writable")


# ------------------------------------------------------------------ running cgd


def last_json(text):
    """The JSON object cgd prints last (Snakemake's own output comes before it)."""
    lines = text.rstrip().splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if lines[i] == "{":
            try:
                return json.loads("\n".join(lines[i:]))
            except json.JSONDecodeError:
                continue
    return None


class Toolkit:
    """Runs `python -m cgd ...` locally and keeps one log file per call."""

    def __init__(self, cfg, iso3, session_dir):
        self.cfg, self.iso3, self.env = cfg, iso3, toolkit_env(cfg)
        self.calls = session_dir / "calls"
        self.calls.mkdir(parents=True, exist_ok=True)

    def run(self, args, echo=True):
        """(exit code, parsed JSON or None, log path). Long stages stream into the log as they run."""
        n = len(list(self.calls.glob("*.log"))) + 1
        log = self.calls / f"{n:04d}-{'-'.join(a for a in args[:3] if '/' not in a)}.log"
        if echo:
            print(f"  $ cgd {' '.join(args)}   (log: {log})", flush=True)
        with log.open("w") as handle:
            code = subprocess.run(
                [cgd_python(self.cfg), "-m", "cgd", *args],
                cwd=HERE,
                env=self.env,
                stdout=handle,
                stderr=subprocess.STDOUT,
            ).returncode
        return code, last_json(log.read_text()), log


# ------------------------------------------------------------------ the agent's tools

TOOLS = [
    {
        "name": "cgd",
        "eager_input_streaming": True,
        "description": "Run a cgd command locally for this country and return its JSON summary, exit code (0 done, "
        "2 done with open failures, 1 error or blocked) and log path. Allowed commands: "
        + ", ".join(sorted(ALLOWED))
        + ". Stages and `build` run here and can take hours. Not allowed: "
        "approve and release (humans only; use request_approval), decide "
        '(use the decide tool). Example args: ["build", "IND", "2020", "--until", "plants"].',
        "input_schema": {
            "type": "object",
            "properties": {
                "args": {"type": "array", "items": {"type": "string"}, "description": "arguments after `cgd`"}
            },
            "required": ["args"],
            "additionalProperties": False,
        },
    },
    {
        "name": "decide",
        "eager_input_streaming": True,
        "description": "Store a decision record and apply its choice to the profile (`cgd decide`). Give the full "
        "record as a JSON string, following templates/decision_record.example.json: id (catalogue ids, "
        "e.g. D-RE-02), kind (decision, or acceptance/waiver with `answers`), years, question, "
        "evidence (check ids with model and reference numbers), options_considered (with "
        "rejected_because), choice (profile path -> value), rationale, sources. country, made_by and "
        "recorded_utc are filled in for you.",
        "input_schema": {
            "type": "object",
            "properties": {"record_json": {"type": "string"}},
            "required": ["record_json"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_file",
        "eager_input_streaming": True,
        "description": "Read a text file (JSON, CSV, YAML, Markdown, logs) from the toolkit folder or this country's "
        "output folder, e.g. <out>/<ISO3>/<year>/stages/plants/plant_cleanup.json or a call log. "
        "Network files (.nc) and other binaries are refused: read stage summaries instead.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "absolute, or relative to the toolkit folder"},
                "start_line": {"type": "integer", "description": "1-based first line"},
                "max_lines": {"type": "integer", "description": "at most 400"},
            },
            "required": ["path", "start_line", "max_lines"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ask_human",
        "eager_input_streaming": True,
        "description": "Ask the person at the console a question and wait for the answer. Use it at the playbook's "
        "stop points that are not record approvals: adding a data source or a national statistic, "
        "updating a pinned source, a choice the catalogue does not cover.",
        "input_schema": {
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
            "additionalProperties": False,
        },
    },
    {
        "name": "request_approval",
        "eager_input_streaming": True,
        "description": "Ask the person at the console to approve a stored record (needed for waivers of failed checks, "
        "and before replay or release). Explain in one or two sentences what they are approving and why.",
        "input_schema": {
            "type": "object",
            "properties": {"record_id": {"type": "string"}, "summary": {"type": "string"}},
            "required": ["record_id", "summary"],
            "additionalProperties": False,
        },
    },
]
TYPES = {"string": str, "integer": int, "array": list, "object": dict}


def invalid_input(name, data):
    """Why a tool input does not fit its schema (None if it does). Eager streaming skips server validation."""
    schema = next(t["input_schema"] for t in TOOLS if t["name"] == name)
    if not isinstance(data, dict):
        return "input is not an object"
    missing = [k for k in schema["required"] if k not in data]
    extra = [k for k in data if k not in schema["properties"]]
    wrong = [
        k
        for k, spec in schema["properties"].items()
        if k in data and (not isinstance(data[k], TYPES[spec["type"]]) or isinstance(data[k], bool))
    ]
    if name == "cgd" and "args" in data and not all(isinstance(a, str) for a in data["args"]):
        wrong.append("args (strings only)")
    problems = [
        f"missing {missing}" if missing else "",
        f"unknown {extra}" if extra else "",
        f"wrong type {wrong}" if wrong else "",
    ]
    return "; ".join(p for p in problems if p) or None


class Tools:
    """The tools the agent may call; each returns (result text, is_error)."""

    def __init__(self, cfg, iso3, toolkit, unattended, model):
        self.cfg, self.iso3, self.toolkit, self.unattended, self.model = cfg, iso3, toolkit, unattended, model
        self.roots = [HERE, countries_dir(cfg), Path(cfg["paths"]["out"]) / iso3]

    def call(self, name, data):
        """(result text, is_error)."""
        problem = invalid_input(name, data)
        if problem:
            return f"INVALID_INPUT: {problem}. Re-issue the call.", True
        return getattr(self, f"tool_{name}")(**data)

    def tool_cgd(self, args):
        """Run an allowed cgd command here."""
        if not args or args[0] not in ALLOWED:
            return f"Not allowed here: cgd {' '.join(args[:1])}. Allowed: {sorted(ALLOWED)}.", True
        if args[0] == "sources" and "--update" in args:
            answer = self.tool_ask_human(
                f"Replace a pinned source with a newer release? (cgd {' '.join(args)}) [yes/no]"
            )[0]
            if not answer.strip().lower().startswith("y"):
                return f"The human did not allow it ({answer.strip()}).", True
        code, out, log = self.toolkit.run(args)
        if out is None:
            tail = log.read_text()[-6000:]
            return json.dumps(
                {"exit_code": code, "log": str(log), "no_json_summary": True, "log_tail": tail}
            ), code != 0
        return json.dumps({"exit_code": code, "log": str(log), "output": out}, default=str), code == 1

    def tool_decide(self, record_json):
        """Store a decision record through `cgd decide`."""
        try:
            record = json.loads(record_json)
        except json.JSONDecodeError as error:
            return f"record_json is not valid JSON: {error}", True
        record.update(
            country=self.iso3,
            recorded_utc=stamp(),
            made_by=record.get("made_by") or f"agent ({self.model}, run_agent.py)",
        )
        record.pop("approved_by", None)  # only a human approves
        drafts = self.toolkit.calls.parent / "records"
        drafts.mkdir(exist_ok=True)
        path = drafts / f"{record.get('id', 'record')}-{stamp().replace(':', '')}.json"
        path.write_text(json.dumps(record, indent=2))
        code, out, log = self.toolkit.run(["decide", self.iso3, str(path)])
        return json.dumps({"exit_code": code, "output": out, "log": str(log)}, default=str), code != 0

    def tool_read_file(self, path, start_line, max_lines):
        """Read part of a text file inside the toolkit or this country's outputs."""
        target = Path(path).expanduser()
        target = (target if target.is_absolute() else HERE / target).resolve()
        if not any(target.is_relative_to(root.resolve()) for root in self.roots):
            return f"Outside the readable folders ({', '.join(map(str, self.roots))}).", True
        if not target.is_file():
            return f"No such file: {target}", True
        if target.suffix in {".nc", ".tif", ".gpkg", ".parquet", ".xlsx", ".pbf"}:
            return "Binary or very large file: read the stage summaries or CSV tables instead.", True
        lines = target.read_text(errors="replace").splitlines()
        first, count = max(start_line, 1), min(max(max_lines, 1), 400)
        chunk = lines[first - 1 : first - 1 + count]
        return (f"{target} lines {first}-{first + len(chunk) - 1} of {len(lines)}:\n" + "\n".join(chunk)), False

    def tool_ask_human(self, question):
        """Ask the person at the console (or say none is available)."""
        print(f"\n[agent asks] {question}")
        if self.unattended:
            return (
                "No human is available (unattended run). Do not proceed with anything that needs a human; "
                "write what you would have asked into the log (cgd log) and continue with the rest."
            ), False
        return input("[your answer] > ").strip() or "(no answer)", False

    def tool_request_approval(self, record_id, summary):
        """Ask the person at the console to approve a stored record."""
        record = countries_dir(self.cfg) / self.iso3 / "decisions" / f"{record_id}.json"
        if not record.exists():
            return f"No stored record {record_id}; store it first (decide or cgd accept).", True
        print(f"\n[approval requested] {record_id}: {summary}\n  record: {record}")
        if self.unattended:
            return "Not approved: no human is available (unattended run). Leave it awaiting approval.", False
        answer = input(f"Approve {record_id} as {self.cfg['human']['name']}? [yes/no/explain] > ").strip()
        if not answer.lower().startswith("y"):
            return f"Not approved. The human said: {answer or 'no'}", False
        code, out, _ = self.toolkit.run(["approve", self.iso3, record_id, "--by", self.cfg["human"]["name"]])
        return json.dumps({"approved": code == 0, "output": out}), code != 0


# ------------------------------------------------------------------ setting up the country


def resolve_country(cfg, name):
    """(ISO3, ISO2, short name) for a country name or code, via country_converter in the toolkit's Python."""
    code = (
        "import country_converter as coco, json, sys; c = coco.CountryConverter(); n = sys.argv[1]; "
        "print(json.dumps([c.convert(n, to=k, not_found=None) for k in ('ISO3', 'ISO2', 'name_short')]))"
    )
    result = subprocess.run([cgd_python(cfg), "-c", code, name], capture_output=True, text=True)
    try:
        iso3, iso2, short = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError, ValueError):
        iso3 = iso2 = short = None
    if not iso3 or isinstance(iso3, list):
        sys.exit(f"Could not identify the country {name!r}; try its ISO3 code")
    return iso3, iso2, short


def setup_country(cfg, toolkit, iso3, iso2, name, years, buses, human):
    """Create the profile if needed and record the node count the user chose (D-GR-01)."""
    profile = countries_dir(cfg) / iso3 / "profile.yaml"
    existed = profile.exists()
    if not existed:
        code, out, log = toolkit.run(["new", iso3, "--years", years or "2020-2025", "--iso2", iso2, "--name", name])
        if code:
            sys.exit(f"cgd new failed: {out} (log {log})")
    code, out, log = toolkit.run(["validate", iso3], echo=False)
    if code:
        sys.exit(f"The profile of {iso3} is not valid: {out} (log {log})")
    if years and existed:
        wanted = years
        have = [line for line in profile.read_text().splitlines() if line.startswith("years:")]
        print(
            f"note: --years {wanted} is used only for a new profile; the existing one says {have[0] if have else '?'}"
        )
    current = out.get("non_default", {}).get("grid.nodes", 50)
    if current == buses:
        return
    record = {
        "id": "D-GR-01",
        "kind": "decision",
        "country": iso3,
        "years": [],
        "question": "How many nodes should the network have?",
        "evidence": [{"note": f"Chosen on the command line: run_agent.py --buses {buses}."}],
        "options_considered": [
            {"option": f"keep {current}", "rejected_because": "the user asked otherwise"},
            {"option": str(buses), "chosen": True},
        ],
        "choice": {"grid.nodes": buses},
        "rationale": "The person running the build chose the resolution"
        + (" (full resolution: every simplified bus is a node)." if buses == "all" else "."),
        "sources": ["run_agent.py command line"],
        "made_by": f"{human} (command line)",
        "recorded_utc": stamp(),
    }
    path = toolkit.calls.parent / "records" / f"D-GR-01-command-line-{stamp().replace(':', '')}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(record, indent=2))
    for args in (["decide", iso3, str(path)], ["approve", iso3, "D-GR-01", "--by", f"{human} (command line)"]):
        code, out, log = toolkit.run(args)
        if code:
            sys.exit(f"Could not record the node count: {out} (log {log})")
    print(f"recorded D-GR-01: grid.nodes {current} -> {buses} (approved by {human}, command line)")


def machine_facts(cfg):
    """What the agent should know about this machine before sizing anything."""
    code = (
        "import importlib.util as u, json, os; print(json.dumps({'cpus': os.cpu_count(), "
        "'ram_gb': round(os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1e9, 1), "
        "'gurobipy_installed': bool(u.find_spec('gurobipy')), 'highspy_installed': bool(u.find_spec('highspy'))}))"
    )
    result = subprocess.run([cgd_python(cfg), "-c", code], capture_output=True, text=True)
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        return {}


# ------------------------------------------------------------------ the conversation


def system_prompt():
    """The skill (SKILL.md without its front matter) plus how this local run differs."""
    text = (SKILL / "SKILL.md").read_text()
    if text.startswith("---"):
        text = text.split("---", 2)[2]
    return (
        text.strip()
        + """

# This run: local, driven by run_agent.py

The skill's references are files you read with read_file:
skill/country-grid-data/references/workflow.md (the procedure in detail),
checks-and-remedies.md (what each check compares and which options fix it),
decision-records.md (record format and an example) and commands.md (commands, outputs, files).
Read workflow.md and checks-and-remedies.md before the first stage.

You build one country on this machine: run stages with the `cgd` tool
(`weather ISO3 YEAR`, `build ISO3 YEAR --until STAGE`, `dispatch ISO3 YEAR`, ...).
A stage can run for hours; the call returns when it is done. Work through: sources status and
fetch, survey, weather for each year, the anchor year stage by stage (read every check after
each `--until`), the other years, dispatch, report.

The node count was chosen by the person on the command line and is recorded as D-GR-01: do not
change it. If it makes the build impossible on this machine (memory, time), say so with numbers
and ask. Size and solver: you are told the machine's CPUs, RAM and installed solvers; gurobipy
without a licence fails at dispatch, so with no usable Gurobi choose HiGHS through D-DS-04.

Human stop points are tools here: request_approval for waivers and any record that must be
approved; ask_human for new data sources or statistics, updating a pinned source, or anything the
catalogue does not cover. If no human is available, record what you would have asked (cgd log)
and carry on with what does not need them.

Write decisions and acceptances with the decide tool (or `cgd accept`), narrate each step with
`cgd log`, and read files with read_file rather than asking for them. When the report is written,
or you cannot go further, end with a short summary for the human: what was built, every
non-default decision with its evidence, open warnings and failures, and what is awaiting approval."""
    )


def first_message(iso3, name, buses, facts):
    """The opening user message: what to build, and this machine's facts."""
    return (
        f"Build {name} ({iso3}) on this machine, at {'full resolution' if buses == 'all' else f'{buses} nodes'}. "
        f"Machine: {json.dumps(facts)}. Start with `cgd status {iso3}` and `cgd sources status {iso3}`: earlier "
        "sessions may have done part of the work, and completed stages are kept."
    )


class Session:
    """The message history, saved after every consistent step so a run can resume."""

    def __init__(self, folder):
        self.file = folder / "session.json"
        data = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.messages = data.get("messages", [])
        self.usage = data.get("usage", {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "turns": 0})

    def save(self):
        """Write the session atomically."""
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"saved_utc": stamp(), "messages": self.messages, "usage": self.usage}, default=str))
        tmp.replace(self.file)

    def count(self, usage):
        """Add one model turn's token use."""
        self.usage["turns"] += 1
        self.usage["input"] += usage.input_tokens or 0
        self.usage["output"] += usage.output_tokens or 0
        self.usage["cache_read"] += getattr(usage, "cache_read_input_tokens", 0) or 0
        self.usage["cache_write"] += getattr(usage, "cache_creation_input_tokens", 0) or 0


def model_turn(client, llm, system, messages):
    """One streamed model turn; re-issued (twice at most) if a tool input arrives as unparseable JSON."""
    params = {
        "model": llm.get("model", "claude-opus-5-5"),
        "max_tokens": int(llm.get("max_tokens", 64000)),
        "system": system,
        "tools": TOOLS,
        "messages": messages,
        "cache_control": {"type": "ephemeral"},
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_config": {"effort": llm.get("effort", "high")},
    }
    attempts = 3
    for attempt in range(attempts):
        try:
            if llm.get("fallbacks", True):
                stream = client.beta.messages.stream(**params, betas=[FALLBACK_BETA], fallbacks="default")
            else:
                stream = client.messages.stream(**params)
            with stream as s:
                return s.get_final_message()
        except ValueError as error:  # tool input that is not JSON at all: ask again
            if attempt == attempts - 1:
                raise
            print(f"  (unparseable tool input from the model, asking again: {error})")
    raise AssertionError("unreachable: the last attempt returns or raises")


def show(message):
    """Print the model's visible text and reasoning summaries."""
    for block in message.content:
        if block.type == "thinking" and getattr(block, "thinking", ""):
            print(f"\033[2m[thinking] {block.thinking.strip()}\033[0m")
        elif block.type == "text" and block.text.strip():
            print(f"\n[agent] {block.text.strip()}")


def truncate(text):
    """Cut a long tool result in the middle, saying so."""
    if len(text) <= MAX_RESULT_CHARS:
        return text
    half = MAX_RESULT_CHARS // 2
    return (
        text[:half]
        + f"\n... [{len(text) - MAX_RESULT_CHARS} characters cut; use read_file on the log] ...\n"
        + text[-half:]
    )


def run(client, llm, tools, session, max_turns):
    """The agent loop: model turn -> tool calls -> results, until the model ends its turn."""
    system = system_prompt()
    while session.usage["turns"] < max_turns:
        message = model_turn(client, llm, system, session.messages)
        session.count(message.usage)
        show(message)
        session.messages.append(
            {"role": "assistant", "content": [b.to_dict(exclude_none=True) for b in message.content]}
        )
        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            print(f"The model declined to continue ({getattr(details, 'category', None)}). Session saved.")
            session.save()
            return 3
        if message.stop_reason in ("end_turn", "stop_sequence"):
            session.save()
            return 0
        if message.stop_reason == "pause_turn":
            session.save()
            continue
        calls = [b for b in message.content if b.type == "tool_use"]
        results = []
        for block in calls:
            if message.stop_reason == "max_tokens":
                text, error = "Your output was cut off at max_tokens before this call was complete; re-issue it.", True
            else:
                print(f"\n[tool] {block.name} {json.dumps(block.input)[:300]}", flush=True)
                text, error = tools.call(block.name, block.input)
                print(f"  -> {'ERROR ' if error else ''}{text[:300]}", flush=True)
            results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": truncate(text), "is_error": error}
            )
        if not results:  # max_tokens with no tool call: let the model continue
            results = [{"type": "text", "text": "Continue."}]
        session.messages.append({"role": "user", "content": results})
        session.save()
        u = session.usage
        print(f"  [turn {u['turns']}: {u['input']:,} in, {u['cache_read']:,} cached, {u['output']:,} out]", flush=True)
    print(f"Stopped after {max_turns} model turns (--max-turns). Resume with --resume.")
    return 4


def main():
    """Parse arguments, set the country up, and run the agent; returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("country", help="country name or ISO code, e.g. India, 'South Africa', BRA")
    parser.add_argument(
        "--buses", default="all", help="nodes to cluster to (an integer, or 'all' for full resolution; default: all)"
    )
    parser.add_argument("--years", help="years of a new profile, e.g. 2020-2025 (default 2020-2025)")
    parser.add_argument("--config", default=str(HERE / "agent_config.toml"))
    parser.add_argument("--resume", action="store_true", help="continue the saved session for this country")
    parser.add_argument("--max-turns", type=int, default=400, help="stop after this many model turns")
    parser.add_argument("--unattended", action="store_true", help="no human at the console: nothing gets approved")
    parser.add_argument("--note", help="with --resume: a message to the agent, e.g. what you approved meanwhile")
    args = parser.parse_args()
    buses = "all" if args.buses == "all" else int(args.buses)
    if buses != "all" and not 2 <= buses <= 20000:
        sys.exit("--buses must be between 2 and 20000, or 'all'")

    cfg = load_config(args.config)
    preflight(cfg)
    iso3, iso2, name = resolve_country(cfg, args.country)
    folder = Path(cfg["paths"]["out"]) / iso3 / "agent"
    toolkit = Toolkit(cfg, iso3, folder)
    session = Session(folder)
    if session.messages and not args.resume:
        sys.exit(f"A saved session exists ({session.file}); pass --resume to continue it, or move it away")
    setup_country(cfg, toolkit, iso3, iso2, name, args.years, buses, cfg["human"]["name"])
    if not session.messages:
        session.messages.append({"role": "user", "content": first_message(iso3, name, buses, machine_facts(cfg))})
    elif session.messages[-1]["role"] == "assistant" or args.note:
        # the history must end with a user turn (a final assistant turn would be read as a prefill)
        text = "The session was resumed. Check `cgd status` and continue where you stopped."
        if args.note:
            text += f" Note from the person running the build: {args.note}"
        if session.messages[-1]["role"] == "user":  # pending tool results: add the note to that turn
            session.messages[-1]["content"] = list(session.messages[-1]["content"]) + [{"type": "text", "text": text}]
        else:
            session.messages.append({"role": "user", "content": text})
    session.save()

    import anthropic

    llm = cfg["llm"]
    client = anthropic.Anthropic(
        api_key=llm["api_key"], base_url=llm.get("base_url") or None, max_retries=int(llm.get("max_retries", 4))
    )
    tools = Tools(cfg, iso3, toolkit, args.unattended, llm.get("model", "claude-opus-5-5"))
    print(f"Building {name} ({iso3}), {'full resolution' if buses == 'all' else f'{buses} nodes'}; session in {folder}")
    try:
        return run(client, llm, tools, session, args.max_turns)
    except KeyboardInterrupt:
        session.save()
        print(f"\nInterrupted; session saved. Resume: python run_agent.py {iso3} --resume")
        return 130
    except anthropic.AuthenticationError:
        sys.exit("The API rejected the key ([llm] api_key / api_key_env)")
    except anthropic.NotFoundError as error:
        sys.exit(
            f"Model or endpoint not found ({llm.get('model')}, {llm.get('base_url') or 'default'}): {error.message}"
        )
    except anthropic.BadRequestError as error:
        session.save()
        sys.exit(
            f"The API rejected the request: {error.message}. If your gateway does not support refusal "
            "fallbacks, set [llm] fallbacks = false."
        )
    except (anthropic.RateLimitError, anthropic.APIStatusError, anthropic.APIConnectionError) as error:
        session.save()
        sys.exit(f"API error after retries ({type(error).__name__}): {error}. Session saved; rerun with --resume.")


if __name__ == "__main__":
    sys.exit(main())
