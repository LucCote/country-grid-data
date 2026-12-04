# Implementation plan

Built in phases, each ending with something usable and a test that proves it. The
starting point is `../country_networks/` (one 1,100-line script plus the NCAR weather
module), which already does most of the transformations; the work is mostly splitting it
into tools, making its choices explicit, and adding the checks and records around it.

## Status (2026-11-18)

The code for every phase exists and its unit tests pass. What needs a full build on real
data, or a human, is still open:

| Phase | Done | Still open |
| --- | --- | --- |
| 0 Pin | `get_pypsa_earth.sh` + `pypsa_earth.pin`: PyPSA-Earth cloned unmodified from GitHub (no patches); `sources/registry.yaml`; `cgd sources fetch` pins and hashes into `lock.json` | run `get_pypsa_earth.sh` on the build machine (pixi install and the data bundle untested so far); fetch every source (lock.json is empty); archive each country's OSM/GADM/WorldPop from the existing 2020 workspaces; confirm DemandCast's licence |
| 1 Skeleton | schema with bounds, records, coverage, manifests, CLI; IND/CHN/BRA profiles ported with their non-default records | a human approves the ported records (`cgd approve`) |
| 2 Port | all stages; equivalence with `country_network.py` on synthetic inputs (plant cleanup, converter merge, demand tail and relabel, renewable and hydro scaling, line raising) | `test_original_build_regression.py` against the original outputs; a full India 2020 / Brazil 2021 regression build against the 2026-11-15 outputs |
| 3 Checks | all 24 checks; every fixture fails as required (as numbers, `tests/test_checks.py`) | fixtures from real files once the regression builds exist |
| 4 Decisions, replay | every catalogue decision maps to profile fields; options implemented: imports, outages, pumped-storage cap, national demand/hydro/capacity references, availability scaling, isolated-grid handling, reservoir hours, cost year; `cgd replay` | replay Brazil 2020–2025 from a clean checkout. Custom population/GDP weights (D-DM-02) need a PyPSA-Earth patch: a proposal |
| 5 Report | `cgd report`: methods.md, validation and check tables, BibTeX, licences, CITATION.cff; `cgd release` with its refusals | figures (tables only so far); Brazil's report read by a human |
| 6 Skill | `skill/country-grid-data/` (SKILL.md and references), `run_agent.py`; linked from `../.claude/skills/country-grid-data/` | the trial country (Thailand or South Africa) with a human watching |
| 7 Release | — | the open decisions below, then v1.0 |

## Phase 0 — Pin what the current datasets used

Before changing anything, make the India/China/Brazil 2020–2025 builds reproducible.

1. ~~Export the local PyPSA-Earth changes as patch files.~~ Replaced (2026-11-18): the toolkit
   runs an unmodified clone of commit `deed2352` from GitHub (`get_pypsa_earth.sh`). The local
   changes were not needed: the hydro guard never triggers with the toolkit's config, and the
   other changes (Texas OSM mapping, file modes) belong to the ERCOT work.
2. Write `sources/registry.yaml` with every input actually used, hashed: Ember yearly and
   monthly CSVs, the IRENA 2025H2 extract, the DemandCast parquet, the GEM tracker files,
   the cost table v0.13.2, each country's GADM file, WorldPop rasters, and each
   country's OpenStreetMap extract with its download date.
3. Copy them into `sources/snapshots/` (large files referenced by hash).

**Done when** every input of the current builds appears in the registry with a hash and
a licence, and `get_pypsa_earth.sh` gives a checkout that `cgd` accepts.

## Phase 1 — Skeleton: profile, decisions, provenance, CLI

1. `cgd/profile.py`: the profile schema (pydantic) with every parameter now hard-coded in
   `country_network.py` or `countries.json`: box, years, nodes, GADM level, carriers,
   thresholds, line-raising settings, resources. Defaults live in the schema, each with
   a one-line description that the report reuses.
2. `cgd/decisions.py`: decision-record schema (template in `templates/`), validation
   (every non-default profile value must be covered by an approved record), and
   `apply(profile, records)`.
3. `cgd/provenance.py`: stage manifests (input hashes, profile hash, decision ids, code
   commit, output hashes).
4. `cgd/cli.py`: `cgd new | sources status | sources fetch | survey | <stage> | build |
   status | replay | report | release`; each prints a compact JSON summary.

**Done when** `cgd new BRA` writes a valid profile, an out-of-bounds value fails
validation, and a non-default value without a decision record is rejected.

## Phase 2 — Port the stages, unchanged in behaviour

Split `country_network.py` into `weather.py`, `grid.py`, `demand.py`, `plants.py`,
`renewables.py`, `hydro.py`, `dispatch.py`, each reading its parameters from the profile
and returning a `StageResult` (see architecture.md). Keep functions under ~40 lines with
docstrings that say what and why.

**Done when** a regression run reproduces the current outputs: India 2020 and
Brazil 2021 networks with identical plant lists, loads, line limits and hydro factors,
and dispatch shedding within 1 MWh. The equivalence tests from 2026-11-18
(`test_simplified.py`: plant cleanup, converter merge, weather) carry over as unit tests.

## Phase 3 — Checks

Implement the catalogue in checks.md, each with references from the registry.
Every problem found in India/China/Brazil becomes a regression fixture that must fail
its check:

| Fixture | Must fail |
| --- | --- |
| India 2020 raw plant list | C-PL-01, C-PL-02 |
| China 2020 before the converter merge | C-GR-01, C-GR-03 |
| China 2020 demand at GADM level 1 | C-DM-03 |
| Network built without the bio relabel | C-PL-03 |
| Brazil 2024 with IRENA-2024 hydro | C-HY-01 |

**Done when** every fixture fails and the corrected builds pass or warn as recorded.

## Phase 4 — Decisions wired to options, and replay

1. Each decision in decisions.md maps to profile fields and, where needed, an option in a
   stage module (e.g. D-DM-05 "scale to Ember annual demand", D-PL-07 "derate by fuel",
   D-RE-02 "scale profiles to Ember generation").
2. `cgd replay <ISO3>` rebuilds every year from profile + records + snapshots, without the
   agent, and compares with the manifests.

**Done when** replaying Brazil 2020–2025 from a clean checkout matches the manifests.

## Phase 5 — Report for papers

`cgd report <ISO3>` produces:
* `methods.md`: data sources and versions, every stage in a paragraph, each non-default
  decision with its evidence, generated from the records;
* validation tables and figures: capacity, generation and demand against Ember by year;
  node load against population; line raises on a map;
* limitations (from open decisions and accepted warnings);
* `CITATION.cff`, BibTeX for every source, the licence table.

**Done when** Brazil's report reads as a paper's methods section without editing, and
every number in it traces to a manifest.

## Phase 6 — Agent skill and a trial country

1. Package agent-playbook.md as `skill/SKILL.md`; install in `.claude/skills/`.
2. Trial on a country with an earlier build to compare against: Thailand or South Africa
   (both built in September 2026 with the regional scripts). A human watches the session;
   every place the agent hesitated or improvised becomes a playbook line, a check, or a
   new decision option.

**Done when** the agent builds the trial country with no code edits, every decision
recorded, and the human agrees with each one.

## Phase 7 — Close the open issues and release India, China, Brazil

Decide D-RE-02 (Brazil wind), D-DM-05 (India demand level), D-PL-06 (China pumped
storage), D-PL-07 (outages), D-GR-07 (imports), Brazil bagasse seasonality; rebuild;
review the reports; deposit version 1.0 with a DOI.

## Testing

* Unit tests per function (small synthetic networks).
* Check fixtures (Phase 3).
* Regression: one small country-year end to end, compared with stored manifests,
  before each release.
* Equivalence tests whenever a stage is refactored (as done for the plant cleanup,
  converter merge and weather downloader).

## Questions for you before Phase 1

1. **Outages (D-PL-07):** a single derating by fuel, or nothing for v1? It decides whether
   shedding results mean anything.
2. **Releases:** Zenodo with a DOI per country, or one combined dataset?
3. **GADM's licence** forbids redistribution: is publishing node loads, not shapes, enough
   for your use?
4. **Scope:** domestic only for v1, or should imports (D-GR-07) be in?
