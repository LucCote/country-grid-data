# Command reference

Run as `cgd <command>` (with `pip install -e .`) or `<PyPSA-Earth env python> -m cgd <command>`
from the toolkit folder. `cgd <command> --help` shows every option.

Every command prints one JSON object on standard output. Long-running commands (stages,
builds) print PyPSA-Earth's and the solver's progress first; the JSON summary is always last.

**Exit codes:** `0` done; `2` done, but a check failed and no record answers it; `1` error or
blocked (the JSON's `error` or `blockers` says why).

**Global options:** `--site FILE` (site settings for this command; default `$CGD_SITE`, else
`site.yaml`), `--version`.

## Set up and inspect

| Command | Does |
| --- | --- |
| `cgd doctor` | readiness checks, each with its fix; `ready`; the paths of the toolkit, docs and skill. Exit 1 if not ready. |
| `cgd new ISO3 --years 2020-2025 [--iso2 XX] [--name NAME]` | create `countries/ISO3/profile.yaml` with every default (names come from `country_converter` if installed) |
| `cgd validate ISO3 [--strict]` | the profile is valid and every non-default value has a decision record (`--strict`: an approved one) |
| `cgd sources list` | every registered source with its fetch method and licence |
| `cgd sources status ISO3` | what is pinned, and coverage gaps with the decisions they trigger |
| `cgd sources fetch SOURCE [--key KEY] [--update]` | pin a source; `--update` replaces the current snapshot |
| `cgd survey ISO3 [--no-fetch]` | Ember's numbers by year, area, offshore wind; writes the derived defaults and compute budget; suggests a node count |
| `cgd status ISO3 [--years Y]` | per year and stage: status, open failures and warnings, stale results; records awaiting approval |
| `cgd checks ISO3 YEAR [--stage STAGE]` | every check with its numbers, thresholds, decisions and the record answering it |

## Build

| Command | Does |
| --- | --- |
| `cgd weather ISO3 YEAR` | download the year's ERA5 cutout for the profile's box |
| `cgd grid\|demand\|plants\|network\|renewables\|hydro\|assemble ISO3 YEAR [--force]` | run one build stage here |
| `cgd build ISO3 YEAR [--until STAGE] [--from STAGE]` | the build stages in order, starting at the first incomplete one; stops at a blocking failure |
| `cgd dispatch ISO3 YEAR [--hours N] [--network FILE]` | full-year hourly dispatch with line raising (`--hours`, `--network`: testing only) |

A stage refuses to run (exit 1, `"status": "blocked"`) when: `cgd survey` has not run, an
earlier stage of the year is incomplete, an earlier stage has a failure no record answers, or
(for grid and network) the anchor year has not finished that stage. `--force` runs it anyway;
the result records that it was forced.

`--years` takes `2020-2025`, `2020,2022` or a mix.

## Decide and record

| Command | Does |
| --- | --- |
| `cgd decide ISO3 RECORD.json` | validate and store a decision record, apply its `choice` to the profile |
| `cgd accept ISO3 --checks C-XX-NN[,…] [--years Y] --reason TEXT [--evidence TEXT] [--sources …] [--by NAME] [--waive]` | record warnings as accepted; `--waive` answers failures, and counts once approved |
| `cgd approve ISO3 RECORD_ID --by NAME` | a human approves a record |
| `cgd propose ISO3 --title --problem --evidence --suggestion` | write `countries/ISO3/proposals/<date>-<title>.md` for an option the toolkit lacks |
| `cgd log ISO3 TEXT` | append a dated entry to `countries/ISO3/LOG.md` |

The record format is in the skill's
[decision-records reference](../skill/country-grid-data/references/decision-records.md).

## Publish

| Command | Does |
| --- | --- |
| `cgd report ISO3` | `report/methods.md`, validation tables, `checks.csv`, `references.bib`, `licences.md`, `CITATION.cff` |
| `cgd replay ISO3 --root DIR [--run]` | prepare a rebuild under DIR from the profile, approved records and snapshots; `--run` also runs every stage of every year here |
| `cgd replay ISO3 --root DIR --compare [--years Y]` | compare the rebuild with the original, stage by stage |
| `cgd release ISO3 --version V --approved-by NAME` | freeze `<out>/ISO3/release/V/`; refuses while anything is unapproved, unanswered or stale |

## Stage summary JSON

```json
{"stage": "plants", "country": "IND", "year": 2020, "status": "complete", "error": null,
 "summary": {"plants": 3012, "relabelled": 189, "duplicates_dropped": 271, "...": "..."},
 "checks": {"C-PL-01": "fail", "C-PL-02": "warn", "C-PL-06": "warn"},
 "not_passing": [{"id": "C-PL-01", "status": "fail", "message": "...", "decisions": ["D-PL-03", "D-PL-04", "D-PL-05"]}],
 "open_failures": ["C-PL-01"], "open_warnings": ["C-PL-02", "C-PL-06"]}
```

What each file of a build contains is in [outputs.md](outputs.md).
