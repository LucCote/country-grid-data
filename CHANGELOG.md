# Changelog

All notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Changes that alter results (defaults,
thresholds, the PyPSA-Earth pin) are marked **results**.

## [Unreleased]

## [0.1.0] - 2026-12-04

First packaged release.

### Added
- The `cgd` toolkit: country profiles with a declarative schema, decision records
  (decisions, acceptances, waivers), pinned and hashed data sources, stage manifests, and a
  command line printing JSON summaries.
- Stages weather, grid, demand, plants, network, renewables, hydro, assemble and dispatch,
  ported from the India/China/Brazil 2020–2025 scripts and shown equivalent to them on
  synthetic inputs.
- 27 checks against Ember, IRENA, WorldPop and national statistics, with regression fixtures
  for every problem found in the original builds.
- Decision options beyond the original scripts: national demand and hydro references, net
  trade, plant derating, pumped-storage cap, bioenergy availability, market fuel and carbon
  prices, inflow placement within turbine capacity, full-resolution networks (`grid.nodes: all`).
- Resumable stages within a compute budget per profile (cores, memory, time), capped by the
  machine.
- Dispatch line raising checkpointed after every round.
- Report generation (methods text from the records, validation tables, BibTeX, licence
  table, CITATION.cff), replay with comparison, and release packaging.
- `cgd doctor`: readiness checks with fixes, and where the toolkit, docs and skill are.
- Site settings: built-in defaults, a site file (`CGD_SITE`, `site.yaml`, `sites/`), and `CGD_*`
  variables; nothing machine-specific in the code.
- The `country-grid-data` agent skill (`SKILL.md` and references) and `run_agent.py`, a local
  agent with a fixed tool set and approvals at the console.
- `get_pypsa_earth.sh`: PyPSA-Earth cloned unmodified from GitHub at the pinned commit
  (`deed2352`), with its environment and data bundle.
- Documentation: getting started, configuration, command reference, outputs, data sources,
  agents, troubleshooting; tables generated from the code and tested against it.
