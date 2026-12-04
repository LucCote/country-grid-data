"""`cgd`: the toolkit's command line. Every command prints a compact JSON summary.

cgd doctor                                            is this machine ready? where is everything?
cgd new ISO3 --years 2020-2025 [--iso2 XX --name N]   create countries/ISO3/profile.yaml
cgd validate ISO3 [--strict]                          profile + decision coverage
cgd sources status ISO3 | list | fetch SOURCE [--key K] [--update]
cgd survey ISO3                                       scale, derived defaults, resources
cgd <stage> ISO3 YEAR                                 run one stage here (weather ... dispatch)
cgd build ISO3 YEAR [--until STAGE] [--from STAGE]    the build stages in order
cgd status ISO3 [--years Y]                           one line per year and stage, open items
cgd checks ISO3 YEAR [--stage S]                      every check with its answer
cgd decide ISO3 RECORD.json                           store a decision record, apply its choice
cgd accept ISO3 --checks C-.. --years Y --reason ...  record warnings as accepted
cgd approve ISO3 RECORD_ID --by NAME                  a human approves a record
cgd propose ISO3 --title T --problem P --evidence E --suggestion S
cgd log ISO3 TEXT                                     append to countries/ISO3/LOG.md
cgd replay ISO3 --root DIR [--run | --compare]        rebuild from profile+records+snapshots
cgd report ISO3                                       methods, validation, citations
cgd release ISO3 --version V --approved-by NAME       freeze a release package
"""

import argparse
import json
import sys
from pathlib import Path

from . import __version__, decisions, runner, sources
from .profile import ProfileError, load_profile, new_profile, save_profile
from .settings import load_settings
from .types import BUILD_STAGES, STAGES, Paths
from .util import parse_years, stamp


def emit(value, code=0):
    """Print a JSON summary and return the exit code (0 done, 2 open failures, 1 error)."""
    print(json.dumps(value, indent=1, default=str))
    return code


def country_names(iso3):
    """(iso2, name) for an ISO3 code, via country_converter when installed."""
    try:
        import country_converter as coco

        cc = coco.CountryConverter()
        iso2, name = cc.convert(iso3, to="ISO2"), cc.convert(iso3, to="name_short")
        if iso2 != "not found":
            return iso2, name
    except ImportError:
        pass
    return None, None


def cmd_new(s, a):
    """`cgd new`: create a profile with every default."""
    paths = Paths(s, a.iso3)
    if paths.profile.exists():
        return emit({"error": f"{paths.profile} exists"}, 1)
    iso2, name = a.iso2, a.name
    if not (iso2 and name):
        found = country_names(a.iso3.upper())
        iso2, name = iso2 or found[0], name or found[1]
    if not (iso2 and name):
        return emit({"error": "give --iso2 and --name (country_converter not installed)"}, 1)
    profile = new_profile(a.iso3, iso2, name, parse_years(a.years))
    save_profile(profile, paths.profile)
    paths.decisions.mkdir(parents=True, exist_ok=True)
    if not paths.log.exists():
        paths.log.write_text(f"# {name} ({a.iso3.upper()}) build log\n\n")
    return emit(
        {
            "created": str(paths.profile),
            "years": profile.years,
            "next": f"cgd sources status {a.iso3.upper()}; cgd survey {a.iso3.upper()}",
        }
    )


def cmd_validate(s, a):
    """`cgd validate`: the profile is valid and every non-default value is covered by a record."""
    try:
        paths, profile, records = runner.context(s, a.iso3, strict=a.strict)
    except (runner.BlockedError, ProfileError) as error:
        return emit({"valid": False, "problems": str(error)}, 1)
    pending = [r["id"] for r in records if not decisions.approved(r)]
    return emit(
        {
            "valid": True,
            "non_default": profile.non_default(),
            "records": [r["id"] for r in records],
            "awaiting_approval": pending,
        }
    )


def source_status(s, profile):
    """Which registered sources are pinned, and the coverage facts that trigger decisions."""
    from . import references

    rows = {}
    for name, spec in sources.registry().items():
        key = sources.key_for(
            name, profile.iso3, profile.get("dispatch.cost_year") if name == "technology_data" else None
        )
        entry = sources.current(name, key)
        rows[name] = {
            "pinned": bool(entry),
            "retrieved": entry and entry["retrieved_utc"],
            "fetch": spec["fetch"],
            "licence": spec["licence"],
        }
    gaps, last_demand = [], references.demand_last_year()
    irena_gen = references.irena_generation_last_year()
    late = [y for y in profile.years if y > last_demand]
    if late:
        gaps.append(f"DemandCast ends {last_demand}: {late} use its profile (D-DM-04)")
    if any(y > irena_gen for y in profile.years):
        gaps.append(
            f"IRENA hydro generation ends {irena_gen}: magnitudes use {irena_gen} (D-HY-02), "
            "then Ember monthly (D-HY-01)"
        )
    return rows, gaps


def cmd_sources(s, a):
    """`cgd sources`: list the registry, pin a source, or report a country's coverage."""
    if a.action == "list":
        return emit(
            {
                k: {"title": v["title"], "fetch": v["fetch"], "licence": v["licence"]}
                for k, v in sources.registry().items()
            }
        )
    if a.action == "fetch":
        context = {"iso3": (a.key or "").upper(), "iso3_lower": (a.key or "").lower(), "cost_year": a.key}
        entry = sources.fetch(s, a.target, a.key or "global", update=a.update, context=context)
        return emit(
            {
                "source": a.target,
                "key": a.key or "global",
                "retrieved_utc": entry["retrieved_utc"],
                "files": len(entry["files"]),
                "sha256": entry["files"][0]["sha256"] if entry["files"] else None,
            }
        )
    profile = load_profile(Paths(s, a.target).profile)
    rows, gaps = source_status(s, profile)
    return emit({"country": profile.iso3, "sources": rows, "coverage_gaps": gaps})


def cmd_survey(s, a):
    """`cgd survey`: the country's scale, derived defaults and compute budget."""
    from . import survey

    paths = Paths(s, a.iso3)
    profile = load_profile(paths.profile)
    facts, profile = survey.run(s, profile, paths, fetch=not a.no_fetch)
    save_profile(profile)
    return emit(facts)


def cmd_stage(s, a):
    """`cgd <stage>`: run one stage here."""
    options = {}
    if a.stage == "dispatch":
        options = {k: v for k, v in {"hours": a.hours, "network": a.network}.items() if v}
    code, out = runner.run_stage(s, a.iso3, a.year, a.stage, force=a.force, **options)
    return emit(out, code)


def cmd_build(s, a):
    """`cgd build`: the build stages in order, from the first incomplete one."""
    code, out = runner.run_build(s, a.iso3, a.year, until=a.until, first=getattr(a, "from"))
    return emit(out, code)


def cmd_status(s, a):
    """`cgd status`: every year and stage, with open items and staleness."""
    paths = Paths(s, a.iso3)
    profile = load_profile(paths.profile)
    records = decisions.load_records(paths)
    years = parse_years(a.years) if a.years else profile.years
    rows = {}
    for y in years:
        yp = paths.for_year(y)
        row = {}
        for stage in STAGES:
            state = runner.stage_state(yp, stage)
            if not state:
                continue
            fails, warns = decisions.open_items(state.get("checks", []), y, records)
            row[stage] = (
                {
                    "status": state.get("status"),
                    "fail": [c["id"] for c in fails],
                    "warn": [c["id"] for c in warns],
                    "stale": runner.stale(yp, profile, stage),
                }
                if state.get("status") == "complete"
                else {"status": state.get("status"), "error": state.get("error")}
            )
        rows[y] = row
    pending = [r["id"] for r in records if not decisions.approved(r)]
    return emit({"country": profile.iso3, "years": rows, "records_awaiting_approval": pending})


def cmd_checks(s, a):
    """`cgd checks`: every check of a year with the record that answers it."""
    paths = Paths(s, a.iso3, a.year)
    records = decisions.load_records(paths)
    out = {}
    for stage in [a.stage] if a.stage else STAGES:
        for c in runner.stage_state(paths, stage).get("checks", []):
            answer = decisions.answer_for(c, a.year, records) if c["status"] != "pass" else None
            out[c["id"]] = {
                "stage": stage,
                "status": c["status"],
                "message": c["message"],
                "threshold": c["threshold"],
                "answered_by": answer and answer["id"],
                "decisions": c["decisions"],
            }
    return emit(out)


def cmd_decide(s, a):
    """`cgd decide`: validate and store a decision record, then apply its choice."""
    paths = Paths(s, a.iso3)
    profile = load_profile(paths.profile)
    record = json.loads(Path(a.record).read_text())
    record.setdefault("recorded_utc", stamp())
    record.setdefault("kind", "decision")
    problems = decisions.validate_record(record, profile.iso3)
    if problems:
        return emit({"stored": False, "problems": problems}, 1)
    if record["kind"] == "decision" and record.get("choice"):
        profile = decisions.apply(profile, record)
    elif record["kind"] == "decision":
        profile.data["decisions"] = sorted(set(profile.data["decisions"]) | {record["id"]})
    target = decisions.store(paths, record)
    save_profile(profile)
    return emit(
        {
            "stored": str(target),
            "applied": record.get("choice", {}),
            "approved": decisions.approved(record),
            "note": "Rerun the affected stages; downstream results are now stale.",
        }
    )


def cmd_accept(s, a):
    """`cgd accept`: record warnings as accepted (or failures as waived, pending approval)."""
    paths = Paths(s, a.iso3)
    profile = load_profile(paths.profile)
    checks = [c.strip() for c in a.checks.split(",")]
    years = parse_years(a.years) if a.years else profile.years
    record = {
        "id": f"A-{'_'.join(checks)}-{years[0]}-{years[-1]}",
        "kind": "waiver" if a.waive else "acceptance",
        "country": profile.iso3,
        "years": years,
        "answers": checks,
        "question": f"Accept {', '.join(checks)} as reported?",
        "evidence": [{"note": a.evidence or a.reason}],
        "options_considered": [],
        "rationale": a.reason,
        "sources": a.sources or [],
        "made_by": a.by,
        "recorded_utc": stamp(),
    }
    problems = decisions.validate_record(record, profile.iso3)
    if problems:
        return emit({"stored": False, "problems": problems}, 1)
    target = decisions.store(paths, record)
    note = "A waiver counts only once a human approves it (cgd approve)." if a.waive else None
    return emit({"stored": str(target), "id": record["id"], "note": note})


def cmd_approve(s, a):
    """`cgd approve`: a human approves a record."""
    record = decisions.approve(Paths(s, a.iso3), a.record_id, a.by)
    return emit({"approved": record["id"], "by": a.by})


def cmd_propose(s, a):
    """`cgd propose`: write a proposal for an option the toolkit lacks."""
    paths = Paths(s, a.iso3)
    name = f"{stamp()[:10]}-{''.join(c if c.isalnum() else '-' for c in a.title.lower())[:50]}.md"
    target = paths.proposals / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"# Proposal: {a.title}\n\nCountry: {paths.iso3}  \nWritten: {stamp()}  \nStatus: open "
        f"(a human reviews it and adds the option to the code with a test)\n\n## Problem\n\n{a.problem}\n\n"
        f"## Evidence\n\n{a.evidence}\n\n## Suggested option\n\n{a.suggestion}\n"
    )
    return emit({"proposal": str(target)})


def cmd_log(s, a):
    """`cgd log`: append a dated entry to the country's LOG.md."""
    paths = Paths(s, a.iso3)
    paths.log.parent.mkdir(parents=True, exist_ok=True)
    with paths.log.open("a") as log:
        log.write(f"\n## {stamp()}\n\n{a.text.strip()}\n")
    return emit({"logged": str(paths.log)})


def cmd_replay(s, a):
    """`cgd replay`: prepare (and run) a rebuild, or compare one with the original."""
    from . import replay

    if a.compare:
        return emit(replay.compare(s, a.iso3, a.root, parse_years(a.years) if a.years else None))
    return emit(replay.start(s, a.iso3, a.root, run=a.run))


def cmd_report(s, a):
    """`cgd report`: methods, validation tables, citations and licences."""
    from . import report

    return emit(report.run(s, a.iso3))


def cmd_release(s, a):
    """`cgd release`: freeze a release package once everything is approved and answered."""
    from . import release

    code, out = release.run(s, a.iso3, a.version, a.approved_by)
    return emit(out, code)


def cmd_doctor(s, a):
    """`cgd doctor`: readiness checks and where everything is."""
    from . import doctor

    out = doctor.run(s)
    return emit(out, 0 if out["ready"] else 1)


def parser():
    """The argument parser for every command."""
    p = argparse.ArgumentParser(prog="cgd", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"cgd {__version__}")
    p.add_argument("--site", help="site file (default: $CGD_SITE, else site.yaml in the toolkit)")
    sub = p.add_subparsers(dest="command", required=True)
    x = sub.add_parser("doctor", help="is this machine ready? where are the toolkit, docs and skill?")
    x.set_defaults(func=cmd_doctor)
    x = sub.add_parser("new")
    x.add_argument("iso3")
    x.add_argument("--years", required=True)
    x.add_argument("--iso2")
    x.add_argument("--name")
    x.set_defaults(func=cmd_new)
    x = sub.add_parser("validate")
    x.add_argument("iso3")
    x.add_argument("--strict", action="store_true")
    x.set_defaults(func=cmd_validate)
    x = sub.add_parser("sources")
    x.add_argument("action", choices=["status", "list", "fetch"])
    x.add_argument("target", nargs="?", help="ISO3 for status, source id for fetch")
    x.add_argument("--key", help="ISO3 for country sources, cost year for technology_data")
    x.add_argument("--update", action="store_true", help="replace the pinned snapshot (a recorded step)")
    x.set_defaults(func=cmd_sources)
    x = sub.add_parser("survey")
    x.add_argument("iso3")
    x.add_argument("--no-fetch", action="store_true")
    x.set_defaults(func=cmd_survey)
    for stage in STAGES:
        x = sub.add_parser(stage, help=f"run the {stage} stage here")
        x.add_argument("iso3")
        x.add_argument("year", type=int)
        x.add_argument("--force", action="store_true", help="run despite blockers (recorded)")
        if stage == "dispatch":
            x.add_argument("--hours", type=int, help="testing: first N hours only, nothing exported")
            x.add_argument("--network", help="testing: dispatch this network file instead")
        x.set_defaults(func=cmd_stage, stage=stage)
    x = sub.add_parser("build")
    x.add_argument("iso3")
    x.add_argument("year", type=int)
    x.add_argument("--until", choices=BUILD_STAGES)
    x.add_argument("--from", choices=BUILD_STAGES)
    x.set_defaults(func=cmd_build)
    x = sub.add_parser("status")
    x.add_argument("iso3")
    x.add_argument("--years")
    x.set_defaults(func=cmd_status)
    x = sub.add_parser("checks")
    x.add_argument("iso3")
    x.add_argument("year", type=int)
    x.add_argument("--stage", choices=STAGES)
    x.set_defaults(func=cmd_checks)
    x = sub.add_parser("decide")
    x.add_argument("iso3")
    x.add_argument("record")
    x.set_defaults(func=cmd_decide)
    x = sub.add_parser("accept")
    x.add_argument("iso3")
    x.add_argument("--checks", required=True)
    x.add_argument("--years")
    x.add_argument("--reason", required=True)
    x.add_argument("--evidence")
    x.add_argument("--sources", nargs="*")
    x.add_argument("--by", default="agent")
    x.add_argument("--waive", action="store_true", help="answer failures (needs a human's approval)")
    x.set_defaults(func=cmd_accept)
    x = sub.add_parser("approve")
    x.add_argument("iso3")
    x.add_argument("record_id")
    x.add_argument("--by", required=True)
    x.set_defaults(func=cmd_approve)
    x = sub.add_parser("propose")
    x.add_argument("iso3")
    for arg in ["--title", "--problem", "--evidence", "--suggestion"]:
        x.add_argument(arg, required=True)
    x.set_defaults(func=cmd_propose)
    x = sub.add_parser("log")
    x.add_argument("iso3")
    x.add_argument("text")
    x.set_defaults(func=cmd_log)
    x = sub.add_parser("replay")
    x.add_argument("iso3")
    x.add_argument("--root", required=True)
    x.add_argument("--years")
    x.add_argument("--run", action="store_true", help="also run every stage of every year here")
    x.add_argument("--compare", action="store_true", help="compare a finished rebuild with the original")
    x.set_defaults(func=cmd_replay)
    x = sub.add_parser("report")
    x.add_argument("iso3")
    x.set_defaults(func=cmd_report)
    x = sub.add_parser("release")
    x.add_argument("iso3")
    x.add_argument("--version", required=True)
    x.add_argument("--approved-by", required=True)
    x.set_defaults(func=cmd_release)
    return p


def main(argv=None):
    """Run the command line; returns the exit code."""
    args = parser().parse_args(argv)
    for attr in ("iso3",):
        if getattr(args, attr, None):
            setattr(args, attr, getattr(args, attr).upper())
    try:
        settings = load_settings(args.site)
    except (FileNotFoundError, ValueError) as error:
        return emit({"error": f"site settings: {error}"}, 1)
    try:
        return args.func(settings, args)
    except (ProfileError, runner.BlockedError, sources.SourceError, FileNotFoundError, ValueError) as error:
        return emit({"error": f"{type(error).__name__}: {error}"}, 1)


if __name__ == "__main__":
    sys.exit(main())
