# country_grid_data (`cgd`)

**Country-scale, hourly, dispatchable [PyPSA-Earth](https://github.com/pypsa-meets-earth/pypsa-earth)
power-system datasets that can be cited, reviewed and rebuilt.**

`cgd` builds a country's transmission grid, demand, power plants, renewables and hydro for
one or more years, then solves a full-year hourly dispatch. Every stage ends with checks
against independent references (Ember, IRENA, WorldPop, national statistics). Every choice
that departs from a default is a written decision record with its evidence. The methods
section of the paper is generated from those records, so the paper and the data cannot drift
apart. An LLM agent can drive the whole procedure through a packaged skill, under rules the
code enforces.

## Why

PyPSA-Earth builds a network for any country, but every country raises judgement calls it
does not flag. Building India, China and Brazil for 2020–2025 found these, each only by
comparing model numbers with reference data:

| Found while building | What happened silently | Effect |
| --- | --- | --- |
| India's plant list | an old database labels large coal stations as oil, next to the same plants from GEM | 61 GW of phantom "oil" capacity; no shedding was ever possible |
| China's grid | each of 171 HVDC converter buses got its own cluster | 200 nodes left ~29 for the AC grid |
| China's demand | province populations were spread evenly by area | remote nodes in western Sichuan got 4–10 GW peaks |
| Bioenergy | fuel types were lower-cased into carriers PyPSA-Earth does not know | all bioenergy dropped (Brazil: 16 GW, 56 TWh) |
| IRENA's 2025H2 extract | missing 2024 hydro generation was read as zero | all hydro removed in 2024–25, in every country |

`cgd` makes that loop (check, decide, record, rebuild) explicit, repeatable and on the record.

## Principles

1. **Code transforms, decisions choose.** Transformations are small, tested functions; every
   choice is a named profile option, never an edit to the code.
2. **Check everything against an independent reference.** Each stage's checks pass, warn or
   fail with numbers.
3. **Every deviation has a record**: evidence, options considered, choice, reason, sources.
4. **Replay without the agent.** The profile, the approved records and pinned snapshots of
   every input rebuild the dataset.
5. **Stop rather than guess.** When no option fits, the agent writes a proposal for a human.

## Quick start

```bash
git clone <this repository> country_grid_data && cd country_grid_data
./get_pypsa_earth.sh                        # PyPSA-Earth at the pinned commit + environment + data bundle
export CGD_PYPSA_EARTH=~/cgd_runs/pypsa-earth
alias cgd="$CGD_PYPSA_EARTH/.pixi/envs/default/bin/python -m cgd"
cgd doctor                                   # readiness checks, each with its fix

cgd sources fetch ember_yearly               # pin each reference dataset once (cgd sources status lists them)
cgd new THA --years 2020-2025
cgd survey THA
cgd weather THA 2020
cgd build THA 2020 --until grid              # one stage at a time for the first year; read the checks
cgd checks THA 2020
cgd build THA 2020 && cgd dispatch THA 2020
cgd report THA                               # methods.md, validation tables, BibTeX, licence table
```

With an LLM agent, `python run_agent.py Thailand --buses 50` builds the country, asking you
at the console for each approval. To give Claude Code the skill, install it as a plugin (this
repository is its own marketplace; the toolkit itself still needs the install above):

```bash
claude plugin marketplace add LucCote/country-grid-data      # github.com
claude plugin install country-grid-data@country-grid-data
```

The repository is mirrored at https://github.com/LucCote/country-grid-data and https://github.mit.edu/luccote/country-grid-data; MIT users can add the marketplace
from either (`claude plugin marketplace add https://github.mit.edu/luccote/country-grid-data.git`).
 [Getting started](docs/getting-started.md) walks through both.

## Documentation

| Guide | |
| --- | --- |
| [Getting started](docs/getting-started.md) | install, pin data, build by hand or with an agent; core concepts |
| [Configuration](docs/configuration.md) | site settings, every profile field, the agent's config |
| [Command reference](docs/cli.md) | every `cgd` command, its options, output and exit codes |
| [Outputs](docs/outputs.md) | every file a build writes, and how to read the networks |
| [Data sources](docs/data-sources.md) | the registry, pinning, national statistics, licences |
| [Running with an agent](docs/agent.md) | the Claude Code skill and `run_agent.py` |
| [Troubleshooting](docs/troubleshooting.md) | common problems and their fixes |

| Reference | |
| --- | --- |
| [Decisions](docs/decisions.md) | every calibration decision: default, options, when to leave the default |
| [Checks](docs/checks.md) | every check: what it compares, thresholds, which decisions address it |
| [Architecture](docs/architecture.md) | components, data flow, provenance and replication |
| [The agent's rules](docs/agent-playbook.md) | what an agent may do, and why |
| [Implementation plan](docs/implementation-plan.md) | phases, acceptance criteria and status |
| [Skill](skill/country-grid-data/SKILL.md) | the procedure an agent follows, with references |

## Repository layout

| Path | Contents |
| --- | --- |
| `cgd/` | the toolkit: profile and decisions, sources, stages, checks, runner, CLI, report |
| `skill/country-grid-data/` | the agent skill: `SKILL.md` and `references/` |
| `run_agent.py`, `agent_config.example.toml` | a local, LLM-driven build of one country |
| `get_pypsa_earth.sh`, `pypsa_earth.pin` | PyPSA-Earth, cloned unmodified from GitHub at the pinned commit |
| `countries/` | profiles and decision records (India, China and Brazil included) |
| `sites/` | a template for site settings (where outputs and inputs go) |
| `templates/` | an example profile and decision record |
| `docs/` | the guides and references above |
| `tests/` | unit tests, check fixtures, equivalence and end-to-end tests |

## Development

```bash
$CGD_PYPSA_EARTH/.pixi/envs/default/bin/python -m pip install -e ".[dev]"
python -m pytest                 # ~10 s; no network, no PyPSA-Earth run
ruff check . && ruff format --check .
python -m cgd.docgen             # refresh the documentation generated from the code
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for adding a decision option, a check or a data source,
and [CHANGELOG.md](CHANGELOG.md) for what changed.

## Status

Version 0.1.0. Every phase of the [implementation plan](docs/implementation-plan.md) is
implemented and unit-tested; end-to-end builds on real data and the regression against the
original India/China/Brazil builds are pending. Outputs depend on datasets with their own
licences: see [data sources](docs/data-sources.md#licences-and-redistribution).
