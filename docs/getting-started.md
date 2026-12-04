# Getting started

This guide takes you from a fresh machine to a built and checked country. It covers two
ways to run the toolkit: by hand, and with an LLM agent driving it (`run_agent.py`). The concepts are the same in all three; read
[Concepts](#concepts) first if you have not used the toolkit before.

## Requirements

| Need | Why | Notes |
| --- | --- | --- |
| Linux or macOS, `git`, `bash` | PyPSA-Earth and the toolkit's scripts | |
| [pixi](https://pixi.sh) | installs PyPSA-Earth's locked environment | `curl -fsSL https://pixi.sh/install.sh \| bash` |
| Disk | weather cutouts, PyPSA-Earth's data bundle, workspaces | ~100 GB for a small country, several hundred for a large one |
| Memory | building and dispatching networks | 64 GB at 50 nodes; 96–160 GB for China-sized countries at 200 nodes; more at full resolution |
| An LP solver | dispatch | Gurobi (licence) or HiGHS (free, slower) |
| Internet access | downloads: ERA5 (NCAR), OpenStreetMap, GADM, WorldPop, Ember, cost tables | |

## 1. Install

```bash
git clone <this repository> country_grid_data && cd country_grid_data
./get_pypsa_earth.sh                      # PyPSA-Earth at the pinned commit, its environment, its data bundle
export CGD_PYPSA_EARTH=~/cgd_runs/pypsa-earth
alias cgd="$CGD_PYPSA_EARTH/.pixi/envs/default/bin/python -m cgd"
cgd doctor                                 # must end with "ready": true
```

`get_pypsa_earth.sh` clones PyPSA-Earth from GitHub at the commit in
[`pypsa_earth.pin`](../pypsa_earth.pin), installs its pixi environment and downloads its
data bundle (tens of GB; it takes hours). `cgd` runs with that environment's
Python and refuses any other PyPSA-Earth checkout, or one with local changes, so results
always come from an unmodified, pinned PyPSA-Earth.

`cgd doctor` reports each readiness check with the fix for anything missing. Where things
go (outputs, snapshots, the PyPSA-Earth clone) is set by a site file and environment
variables: see [configuration.md](configuration.md). The defaults put everything under
`~/cgd_runs`.

Optionally, `pip install -e .` in the toolkit folder (with the same Python) adds a `cgd`
command; install from a clone, not a wheel, because the toolkit reads its catalogues from
`docs/`.

## 2. Pin the reference data

```bash
cgd sources fetch ember_yearly
cgd sources fetch ember_monthly
cgd sources fetch irena_statistics
cgd sources fetch demandcast
cgd sources fetch powerplantmatching_inputs
cgd sources fetch technology_data --key 2020
```

Each source is copied once into the snapshots folder and its SHA-256 recorded in
`cgd/sources/lock.json`; builds read only these copies. OpenStreetMap, GADM and WorldPop are
pinned automatically the first time a grid stage downloads them. See
[data-sources.md](data-sources.md).

## 3. Build a country by hand

```bash
cgd new THA --years 2020-2025             # countries/THA/profile.yaml, every value at its default
cgd sources status THA                     # coverage gaps and the decisions they trigger
cgd survey THA                             # weather box, carriers, compute budget; suggested node count
cgd weather THA 2020                       # every year, before its build
cgd build THA 2020 --until grid            # the anchor year, one stage at a time
cgd checks THA 2020                        # read every check; answer each warning and failure
cgd build THA 2020 --until demand          # ... and so on to assemble
cgd build THA 2021                         # the other years reuse the anchor's grid
cgd dispatch THA 2020                      # full-year hourly dispatch, lines raised until nothing is shed
cgd report THA                             # methods.md, validation tables, BibTeX, licences
```

Stages can run for hours (the weather download, the network stage and the dispatch above
all); run them where they can finish undisturbed, for example under `nohup` or in a terminal
multiplexer. An interrupted stage resumes where it stopped when you run it again, and a
dispatch resumes after its last completed line-raising round. Each stage uses at most the
compute budget in the profile's `resources` (sized by `cgd survey`), capped by the machine.

A failed check that no record answers stops the next stage. You answer it with a decision
record (`cgd decide THA record.json`) that changes a profile option and reruns, or with an
acceptance (`cgd accept`). [decisions.md](decisions.md) lists every option;
[checks.md](checks.md) every check. The skill's
[checks-and-remedies](../skill/country-grid-data/references/checks-and-remedies.md) maps
each check to the options that fix it.

## 4. With an LLM agent

`run_agent.py` builds one country on this machine with an agent that follows the
[country-grid-data skill](../skill/country-grid-data/SKILL.md): it runs the stages, reads
every check, writes decision records and acceptances, and logs each step. It cannot edit
code, approve records or release; when a record needs approving it asks you at
the console. See [agent.md](agent.md).

```bash
pip install anthropic                                 # in any Python >= 3.11
cp agent_config.example.toml agent_config.toml        # API key, output folders; chmod 600
python run_agent.py Thailand --buses 50
```

To use the skill from Claude Code instead, link the skill folder into your skills
directory (see [agent.md](agent.md#using-the-skill-in-claude-code)).

## 5. Review and release

`cgd report THA` writes `report/methods.md`, generated from the profile and the decision
records, so the paper's methods and the data cannot drift apart. A human reviews it,
approves the records (`cgd approve THA <id> --by <name>`), fills in
`countries/THA/citation.yaml` and runs `cgd release THA --version 1.0 --approved-by <name>`,
which refuses while anything is unapproved, unanswered or stale.

## Concepts

* **Profile** (`countries/ISO3/profile.yaml`): every parameter of a country's build. Each
  field has a default, bounds and the catalogue decision that governs it.
* **Stage**: one step of the build (weather, grid, demand, plants, network, renewables,
  hydro, assemble, dispatch). Each writes its artifacts, a short JSON summary, its checks and
  a manifest of inputs, code versions and outputs with hashes.
* **Check** (`C-XX-NN`): a model number compared with an independent reference; pass, warn
  or fail.
* **Decision** (`D-XX-NN`): a catalogued choice with a default and predefined options.
  Leaving the default needs a **decision record**: evidence, options considered, choice,
  reason, sources. Records generate the report's methods text.
* **Snapshot**: a pinned, hashed copy of an input. Replay rebuilds a country from the profile,
  approved records and snapshots alone (`cgd replay`).

The design behind these is in [architecture.md](architecture.md).
