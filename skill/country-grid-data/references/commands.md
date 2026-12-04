# Commands, outputs and files

Run `cgd` as `<PyPSA-Earth env python> -m cgd ...` from the toolkit folder. Every command
prints one JSON object. Exit codes: **0** done; **2** done, with failures no record answers;
**1** error or blocked (the JSON's `error` or `blockers` says why).

## Commands

| Command | Does |
| --- | --- |
| `cgd doctor` | readiness checks with fixes; paths of the toolkit, docs and skill |
| `cgd new ISO3 --years 2020-2025` | create `countries/ISO3/profile.yaml` with every default |
| `cgd validate ISO3 [--strict]` | profile valid and every non-default value covered by a record (`--strict`: approved) |
| `cgd sources status ISO3` | which sources are pinned; coverage gaps and the decisions they trigger |
| `cgd sources fetch SOURCE [--key K] [--update]` | pin a source once (`--update` replaces it: ask the human first) |
| `cgd survey ISO3` | country scale, derived defaults, compute budget, `attention` list |
| `cgd <stage> ISO3 YEAR` | run one stage here: `weather grid demand plants network renewables hydro assemble dispatch` |
| `cgd build ISO3 YEAR [--until STAGE] [--from STAGE]` | the build stages (grid → assemble) in order, from the first incomplete one |
| `cgd status ISO3 [--years Y]` | per year and stage: status, open fails and warns, stale results; records awaiting approval |
| `cgd checks ISO3 YEAR [--stage S]` | every check with its numbers and the record that answers it |
| `cgd decide ISO3 RECORD.json` | store a decision record and apply its choice |
| `cgd accept ISO3 --checks C-.. [--years Y] --reason ... [--evidence ...] [--waive]` | record warnings as accepted (`--waive`: failures; needs approval) |
| `cgd approve ISO3 ID --by NAME` | **human only**: approve a record |
| `cgd propose ISO3 --title --problem --evidence --suggestion` | write a proposal for a missing option and stop |
| `cgd log ISO3 TEXT` | append to `countries/ISO3/LOG.md` |
| `cgd report ISO3` | methods, validation tables, BibTeX, licences, CITATION.cff |
| `cgd replay ISO3 --root DIR [--run \| --compare]` | rebuild from profile, approved records and snapshots; compare |
| `cgd release ISO3 --version V --approved-by NAME` | **human only**: freeze a release package |

## A stage's JSON

```json
{"stage": "plants", "country": "IND", "year": 2020, "status": "complete",
 "summary": {"...": "<= ~40 numbers"},
 "checks": {"C-PL-01": "fail", "C-PL-02": "warn", "C-PL-06": "warn"},
 "not_passing": [{"id": "C-PL-01", "status": "fail", "message": "...", "decisions": ["D-PL-03", "D-PL-04", "D-PL-05"]}],
 "open_failures": ["C-PL-01"], "open_warnings": ["C-PL-02", "C-PL-06"]}
```

A blocked stage returns `"status": "blocked"` and `blockers`: earlier stages not complete,
failed checks not answered, the anchor year not ahead, or `cgd survey` not run.

## Where things are

`<out>` is the output folder (`cgd doctor` → `paths.out`).

| Path | Content |
| --- | --- |
| `countries/ISO3/profile.yaml` | every parameter of the build, with comments |
| `countries/ISO3/decisions/` | decision records (`superseded/` keeps replaced ones) |
| `countries/ISO3/proposals/`, `LOG.md`, `citation.yaml` | proposals, the narrative log, citation metadata |
| `<out>/ISO3/YEAR/stages/<stage>/result.json`, `manifest.json` | a stage's summary and checks; its inputs, code and outputs with hashes |
| `<out>/ISO3/YEAR/checks.json`, `manifest.json` | every stage's checks and manifests for the year |
| `<out>/ISO3/YEAR/network_pypsa_earth.nc` | the built network |
| `<out>/ISO3/YEAR/dispatch/` | `dispatch_solved.nc`, `network_dispatch.nc`, `line_adjustments.csv`, `dispatch_status.json` |
| `<out>/ISO3/YEAR/stages/plants/plant_cleanup.json` | every plant relabelled or dropped, and the Ember scaling |
| `<out>/ISO3/report/` | `methods.md`, validation CSVs, `references.bib`, `licences.md`, `CITATION.cff` |
| `<out>/ISO3/agent/` | run_agent.py sessions: messages, one log per tool call |
