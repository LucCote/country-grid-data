# Architecture

## The pieces

```
                 ┌───────────────────────────── agent (follows agent-playbook.md) ───┐
                 │ runs tools · reads summaries and checks · writes decision records  │
                 └───────┬───────────────────────────────▲────────────────────────────┘
                         │ cgd <stage> <ISO3> <year>      │ JSON summary + check results
                         ▼                                │
 countries/<ISO3>/       ┌─────────────────────────────────┴───────────────┐
   profile.yaml ───────▶ │ cgd: one Python module per stage (pure, small)  │ ◀── sources/: pinned
   decisions/*.json      │ weather → grid → demand → plants → renewables   │     reference data
                         │ → hydro → assemble → dispatch → report          │     (registry +
                         └───────┬─────────────────────────────────────────┘      snapshots)
                                 │ artifacts + manifest per stage
                                 ▼
             <out>/<ISO3>/<year>/  networks, tables, checks.json, manifest.json
             <out>/<ISO3>/report/  methods.md, validation tables/figures, CITATION, BibTeX
```

| Component | Role | Agent can… |
| --- | --- | --- |
| **Country profile** (`countries/<ISO3>/profile.yaml`) | Every parameter of the build: box, years, node count, data sources, thresholds, chosen options. The only thing that differs between countries. | edit, but only through a decision record |
| **Decision records** (`countries/<ISO3>/decisions/D-*.json`) | Why each non-default profile value was chosen: evidence, options, choice, sources. | write; a human approves |
| **Source registry** (`sources/registry.yaml` + snapshots) | Every external dataset: URL, version or release date, licence, citation, and the SHA-256 of the copy used. | add a source (human approves) |
| **Stage modules** (`cgd/*.py`) | Deterministic transformations, one module per stage, each function short and documented. | call only, never edit during a run |
| **Checks** (`cgd/checks/`) | Compare model numbers with references; return pass/warn/fail with values. | call; must answer every warn/fail |
| **Runner** (`cgd/runner.py`, `cgd/cli.py`) | `cgd <stage> <ISO3> <year>`; prints a compact JSON summary. | call |
| **Report generator** (`cgd/report.py`) | Methods text, decision table, validation tables, limitations, BibTeX, licences, from the records. | call |
| **PyPSA-Earth** (`pypsa_earth.pin`, fetched by `get_pypsa_earth.sh`) | Builds OSM grid, shapes, profiles, plants, base network. | never edited: an unmodified GitHub clone of the pinned commit |

## Layout (as built)

The layout below was the proposal; the code follows it with these differences:

* **A `network` stage** sits between `plants` and `renewables`. PyPSA-Earth's workflow needs demand
  and plants before it simplifies the grid, and the converter merge works on the simplified
  network, so simplification, the merge, the anchor's clustering and clustering run there.
  `grid` builds (anchor) or copies (other years) the base grid only. `renewables`, `hydro` and
  `assemble` then edit the clustered network, each writing its own file
  (`<year>/stages/<stage>/network.nc`), so a rerun never scales twice. `assemble` applies imports,
  outages and the pumped-storage cap, and publishes `<year>/network_pypsa_earth.nc`.
* **No pydantic.** PyPSA-Earth's pixi environment lacks it, so the schema is declarative
  (`cgd/profile.py`: default, bounds, decision id, description per field). `profile.yaml` is
  rewritten from the schema, so its comments survive every `cgd decide`.
* **Country-dependent defaults** (weather box, renewable carriers) are computed by `cgd survey`
  into the profile's `derived:` section; a value equal to it counts as default.
* **Sources:** one fetcher per *method* (url, local, workspace, manual), not per source.
  PyPSA-Earth's own downloads (OSM, GADM, WorldPop) are archived from the workspace after the grid
  stage, and later builds link the snapshots back so nothing is downloaded twice.
* **Weather** is `cgd/ncar_era5.py`, an unchanged copy of `country_networks/ncar/era5.py`.
* **PyPSA-Earth is not maintained here.** `get_pypsa_earth.sh` clones it from GitHub at the commit
  in `pypsa_earth.pin`, installs its pixi environment, and downloads its data bundle with its own
  `retrieve_databundle_light` rule. `cgd` refuses a checkout at another commit or with local changes,
  so a PyPSA-Earth used (and modified) for other work is never picked up by accident. There are no
  patches: the toolkit always sets the hydro normalization method, which made the run-time guard of
  the original scripts unnecessary.
* **Dispatch checkpoints** its raised limits after every round; an interrupted run resumes there.
* **Answering checks:** records are `decision`, `acceptance` (answers warnings) or `waiver` (answers
  failures; counts only once approved). The runner refuses a stage while an earlier stage of the
  same year has an unanswered failure.
* **Site settings** (`cgd/settings.py`): built-in defaults under `~/cgd_runs`, then a site file
  (`$CGD_SITE` or `site.yaml`; `sites/example.yaml` is a template), then `CGD_*` variables.
  Nothing about a particular machine is in the code. `cgd doctor` checks the result and prints where everything is.
* **Catalogues live in the docs.** `docs/decisions.md` is parsed at run time for the decision ids,
  and parts of `docs/configuration.md`, `docs/checks.md` and `docs/data-sources.md` are generated
  from the code (`python -m cgd.docgen`); tests fail when either side drifts.
* **The agent procedure is a skill** (`skill/country-grid-data/`): a short `SKILL.md` and
  references loaded on demand. `run_agent.py` gives the same skill to an agent running locally,
  with a fixed set of tools and approvals at the console.

The layout originally proposed (kept for the record; the repository tree is the current one):

```
country_grid_data/
  cgd/
    cli.py            `cgd <stage> ...` → JSON summary on stdout, artifacts on disk
    profile.py        load and validate a profile against its schema; defaults live here
    decisions.py      read/write/validate decision records; apply them to the profile
    provenance.py     manifests: inputs (hashes), code version, profile hash, outputs (hashes)
    sources/          registry.yaml + one small fetcher per source (ember, irena, demandcast,
                      gadm, worldpop, osm, gem, ncar_era5), each storing a hashed snapshot
    weather.py        ERA5 cutout from NCAR (today: country_networks/ncar/era5.py)
    grid.py           OSM grid via PyPSA-Earth; HVDC converter merge; islands; clustering;
                      anchor-year reuse
    demand.py         DemandCast; end-of-data gaps; proxy years; spatial split (GADM level)
    plants.py         vintage filter; bio relabel; name/fuel fixes; duplicates; Ember totals
    renewables.py     capacity totals; capacity-factor diagnostics
    hydro.py          monthly energy scaling; reservoir storage
    dispatch.py       least-cost dispatch; line raising; shedding classification
    checks/           one module per family (see checks.md)
    report.py         methods.md, tables, figures, CITATION.cff, BibTeX
  get_pypsa_earth.sh    (as built: replaces the patch files below) clone + environment + data bundle
  pypsa_earth_patches/  the local PyPSA-Earth changes as patch files, applied to a clean
                        checkout of the pinned commit
  countries/<ISO3>/     profile.yaml, decisions/, report.md   (in git)
  skill/SKILL.md        the agent playbook packaged as a Claude Code skill
  tests/                unit tests per module; regression test on a small country
```

## Stage contract

Every stage is a function with the same shape, so the agent always reads the same kind of output:

```python
def run(profile: Profile, year: int, paths: Paths) -> StageResult: ...

@dataclass
class StageResult:
    outputs: dict[str, Path]        # artifacts written (also hashed in the manifest)
    summary: dict                   # <= ~40 numbers the agent needs (totals, counts, shares)
    checks: list[CheckResult]       # run automatically at the end of the stage
    provenance: dict                # inputs and their hashes, code version, profile hash

@dataclass
class CheckResult:
    id: str                         # e.g. "C-PL-02"
    status: Literal["pass", "warn", "fail"]
    value: float; reference: float | None; threshold: str
    message: str                    # one plain sentence with the numbers
    decisions: list[str]            # decision ids that address it, e.g. ["D-PL-03"]
```

* A **fail** stops the pipeline until a decision record resolves it (or a human waives it).
* A **warn** proceeds, but the agent must either act on it or record why not ("accepted").
* The summary is small on purpose: the agent reasons over numbers, never over raw
  networks (a large country's network is several GB).

## Where the judgement goes

```
check fails ──▶ agent reads checks.md entry ──▶ candidate decisions (decisions.md)
     ▲                                                │
     │                                                ▼
 rerun stage ◀── profile updated ◀── decision record written (evidence, choice, sources)
```

The agent picks among the predefined options of a decision, or sets its parameters
within documented bounds. It does not write new transformation code inside a run.
If no option fits, it writes a **proposal** (`countries/<ISO3>/proposals/`) describing
the problem, the evidence and a suggested new option; a human reviews it and adds the
option to the code with a test. This keeps every transformation reviewed and reusable.

## Provenance and replication

* **Pinned code.** Toolkit git commit; PyPSA-Earth commit (`pypsa_earth.pin`, today `deed2352`,
  v0.8.0-110), unmodified; its pixi lock file; solver name and version.
* **Pinned data.** Every external file is fetched once into `sources/snapshots/` with its
  URL, retrieval date and SHA-256 in the registry. Updating sources (e.g. a new Ember
  release) is a deliberate, recorded step that creates a new snapshot. Things that change
  daily are archived as used: the OpenStreetMap extract and its date, GEM tracker files,
  the Ember CSVs.
* **Manifests.** Each stage writes `manifest.json`: input hashes, profile hash, decision
  ids in force, code versions, output hashes.
* **Replay.** `cgd replay <ISO3>` rebuilds every year from the profile, the decisions and
  the snapshots, without the agent, and compares output hashes with the manifests. The
  network files themselves are not bit-identical across solver versions, so dispatch
  outputs are compared within tolerances (objective to 1e-6, shedding to 1 MWh).
* **Release.** A country release is a frozen data package: networks (netCDF), tables
  (CSV), `report/`, `CITATION.cff`, licence table, all manifests, deposited with a DOI
  (e.g. Zenodo). The report's methods section is generated from the decision records,
  so the paper and the data cannot drift apart.

## Licences to track per source (confirm each when registering)

| Source | Licence as we understand it | Consequence |
| --- | --- | --- |
| OpenStreetMap | ODbL | derived grid must credit OSM; share-alike for the database |
| ERA5 (via NCAR) | Copernicus licence | attribution |
| GEM trackers | CC BY 4.0 | attribution |
| Ember | CC BY 4.0 | attribution |
| IRENA statistics | non-commercial use (stated in PyPSA-Earth's code) | note in licence table |
| GADM | non-commercial; no redistribution without permission | do not redistribute shapes; publish derived node loads only |
| WorldPop | CC BY 4.0 | attribution |
| DemandCast | to be confirmed | check before release |

## Compute model

* Stages are resumable: completed stages are kept, an interrupted stage restarts where it
  stopped, and the dispatch checkpoints its line raising after every round.
* Each stage's compute budget (`resources` in the profile: cores, memory, time) is sized from
  the country's measured scale (buses, demand) by `cgd survey` and capped by the machine at run
  time: e.g. China at 200 nodes was built with 96 GB, and its dispatch ran out of memory at 96 GB.
* Solver licences are a shared resource: a dispatch waits for a free Gurobi session rather
  than failing.
