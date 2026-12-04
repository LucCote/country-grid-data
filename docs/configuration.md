# Configuration

Three things are configured, at three levels of formality:

| What | Where | Changed by | Recorded |
| --- | --- | --- | --- |
| The machine: output folders, PyPSA-Earth location | site file and environment variables | anyone, freely | in each manifest |
| A country's build: every modelling parameter | `countries/ISO3/profile.yaml` | `cgd decide` only (a non-default value needs a decision record) | the profile, the records, each manifest |
| The local agent: LLM endpoint and key | `agent_config.toml` | anyone, freely | not recorded |

## Site settings

Settings are resolved in this order, later winning:

1. **Built-in defaults**: everything under `~/cgd_runs`.
2. **A site file**: `$CGD_SITE` if set, else `site.yaml` in the toolkit folder if it exists.
   `~` and `$VARS` are expanded in its paths.
3. **Environment variables**, one per setting.

| Setting | Variable | Default | Meaning |
| --- | --- | --- | --- |
| `out` | `CGD_OUT` | `~/cgd_runs` | networks, workspaces, logs, reports (hundreds of GB for a large country) |
| `snapshots` | `CGD_SNAPSHOTS` | `<out>/snapshots` | pinned copies of every input |
| `pypsa_earth` | `CGD_PYPSA_EARTH` | `<out>/pypsa-earth` | the clean PyPSA-Earth clone made by `get_pypsa_earth.sh` |
| `countries` | `CGD_COUNTRIES` | `countries/` in the toolkit | profiles and decision records; keep in version control |

`cgd --site FILE ...` uses a site file for one command. `cgd doctor` shows where the
settings came from (`settings` check) and whether each folder is usable.

[`sites/example.yaml`](../sites/example.yaml) is a commented template. Set `CGD_SITE` and the
`CGD_*` variables in your shell profile so every shell (and `run_agent.py`) sees the same
settings.

## The country profile

`cgd new ISO3 --years 2020-2025` writes a profile with every field at its default, each
with a comment naming its decision and meaning. Do not edit it by hand: write a decision
record and run `cgd decide ISO3 record.json`, which validates the record, stores it in
`countries/ISO3/decisions/`, applies its choice and rewrites the profile. Any value that
differs from its default without a covering record stops every stage (`cgd validate ISO3`
lists the problems). [decisions.md](decisions.md) explains each decision, its options and
when to leave the default.

Two fields hold country-dependent defaults that `cgd survey` computes into the profile's
`derived:` section (the weather box and the renewable carriers); the computed value counts as
the default. `resources:` is the compute budget (`cpus`, `mem`, `time`) of the `build` stages
(Snakemake's cores and memory) and of `dispatch` (solver threads, memory, and the time budget
after which line raising stops and saves its results). It is sized by the survey, capped by
the machine at run time, and is not a modelling choice, so it needs no record. `thresholds:` overrides a check's
thresholds; that override is a decision.

<!-- generated:profile-fields -->
| Field | Default | Allowed | Decision | Meaning |
| --- | --- | --- | --- | --- |
| `country.iso3` | required | str | — | ISO 3166 alpha-3 code |
| `country.iso2` | required | str | — | ISO 3166 alpha-2 code (PyPSA-Earth's country key) |
| `country.name` | required | str | — | country name |
| `years` | required | years | — | calendar years to build |
| `anchor_year` | `None` | 1990–2100 | D-GR-04 | year whose grid and clustering all years share (default: first year) |
| `weather.box` | computed by `cgd survey` | box | D-WX-01 | weather box in degrees: country bounds + 1 degree, 0.3-degree grid |
| `weather.source` | `ncar_era5` | `ncar_era5` \| `copernicus_cds` | D-WX-02 | ERA5 source |
| `grid.nodes` | `50` | 2–20000 or `all` | D-GR-01 | number of network nodes after clustering, or 'all' to keep every simplified bus (full resolution) |
| `grid.merge_converter_buses` | `True` | bool | D-GR-02 | merge HVDC converter buses into their AC bus |
| `grid.isolated_grids` | `merge` | `merge` \| `keep` \| `drop` | D-GR-03 | small isolated grids: merge into the backbone, keep, or drop |
| `grid.merge_isolated_below_load_share` | `0.02` | 0–0.2 | D-GR-03 | isolated grids below this share of national load are merged (or dropped) |
| `grid.line_s_max_pu` | `0.7` | 0.5–1 | D-GR-06 | usable share of each line's thermal rating |
| `grid.cross_border` | `none` | `none` \| `ember_net_imports` \| `ember_net_trade_by_demand` | D-GR-07 | cross-border trade: none; Ember's annual net imports (or exports) as a flat flow at the import buses; or the same spread over all buses by demand |
| `grid.import_buses` | `[]` | list | D-GR-07 | buses where net imports enter (equal split) |
| `demand.source` | `demandcast` | `demandcast` \| `national_hourly` | D-DM-01 | hourly demand source |
| `demand.national_source` | `None` | str | D-DM-01 | registry id of a national hourly demand series (columns time, mw) |
| `demand.gadm_level` | `2` | `1` \| `2` \| `3` | D-DM-02 | GADM level of the units whose population (40%) and GDP (60%) split demand over nodes |
| `demand.max_tail_gap_hours` | `12` | 0–48 | D-DM-03 | longest end-of-source gap that is filled (longer: stop) |
| `demand.beyond_source` | `previous_year` | `previous_year` \| `scale_to_ember` | D-DM-04 | years after the demand source ends |
| `demand.annual_level` | `as_source` | `as_source` \| `scale_to_ember` \| `scale_to_national` | D-DM-05 | annual demand level |
| `plants.relabel_bio` | `True` | bool | D-PL-02 | relabel Solid Biomass/Biogas/Waste as Bioenergy |
| `plants.fuel_from_name` | `True` | bool | D-PL-03 | a thermal plant's name overrides a contradicting fuel |
| `plants.duplicate_km` | `5.0` | 0–50 | D-PL-04 | drop old-database plants within this distance of a GEM plant of the same fuel (0: off) |
| `plants.status_filter` | `None` | str | D-PL-01 | extra pandas query on the plant list (e.g. status) |
| `plants.totals_reference` | `ember` | `ember` \| `national` \| `none` | D-PL-05 | reference that fleet totals are scaled to |
| `plants.max_scale_up` | `1.5` | 1–5 | D-PL-05 | largest upward scaling of a fuel's fleet |
| `plants.pumped_storage` | `as_matched` | `as_matched` \| `cap_to_reference` | D-PL-06 | pumped storage capacity |
| `plants.outages` | `none` | `none` \| `derate_by_fuel` | D-PL-07 | plant availability |
| `plants.imputed_date_min_plants` | `5` | 2–1000 | D-PL-08 | a non-integer DateIn shared by this many plants of one fuel is powerplantmatching's filled-in mean and is flagged DateIn_imputed |
| `plants.bioenergy_availability` | `full` | `full` \| `ember_generation` | D-PL-09 | biomass availability: full, or a constant availability so available energy equals Ember's bioenergy generation |
| `plants.forced_outage_rates` | `{}` | mapping | D-PL-07 | forced-outage rate by carrier (0-0.5), used with derate_by_fuel |
| `renewables.carriers` | computed by `cgd survey` | list | D-RE-03 | renewable carriers built (offshore wind if the country has any) |
| `renewables.capacity_reference` | `ember` | `ember` \| `irena_only` \| `national` | D-RE-01 | solar/wind capacity after IRENA's estimate |
| `renewables.capacity_factors` | `as_weather` | `as_weather` \| `scale_to_ember` | D-RE-02 | solar/wind capacity factors |
| `hydro.energy_reference` | `ember_monthly` | `ember_monthly` \| `irena_annual` \| `national_monthly` | D-HY-01 | monthly hydro energy is scaled to |
| `hydro.irena_normalization_year` | `None` | 2000–2100 | D-HY-02 | IRENA year for PyPSA-Earth's hydro magnitudes (default: min(year, last IRENA generation year)) |
| `hydro.inflow_placement` | `within_turbine_capacity` | `within_turbine_capacity` \| `as_weather` | D-HY-04 | each month, reservoir inflow above what a unit's turbines can pass moves to units with room (as_weather: PyPSA-Earth's split, which spills) |
| `hydro.turbine_share` | `0.9` | 0.5–1 | D-HY-04 | share of its turbines' monthly capacity a reservoir is given |
| `hydro.reservoir_hours` | `None` | 1–10000 | D-HY-03 | reservoir storage hours where unknown (default: PyPSA-Earth's 6 h) |
| `dispatch.voll` | `10000.0` | 100–1e+06 | D-DS-01 | value of lost load per MWh |
| `dispatch.shedding_target` | `zero` | `zero` | D-DS-02 | shedding target for line raising |
| `dispatch.line_raising.price_share` | `0.1` | 0.01–1 | D-DS-03 | raise lines priced at this share of VoLL in shedding hours |
| `dispatch.line_raising.first_step` | `0.25` | 0.05–1 | D-DS-03 | first raise (doubles when repeated, max +100%) |
| `dispatch.line_raising.max_rounds` | `15` | 0–50 | D-DS-03 | most raising rounds |
| `dispatch.solver` | `gurobi` | `gurobi` \| `highs` | D-DS-04 | LP solver (interior point, no crossover) |
| `dispatch.cost_year` | `2020` | `2020` \| `2025` \| `2030` | D-DS-05 | technology-data cost year for fuel and O&M costs |
| `dispatch.fuel_prices` | `technology_data` | `technology_data` \| `market_monthly` | D-DS-05 | fuel prices: technology-data's single price, or each month's market price (TTF gas, South African coal, Brent; World Bank Pink Sheet) |
| `dispatch.carbon_price` | `none` | `none` \| `eu_ets_monthly` | D-DS-05 | carbon price in the marginal cost: none, or each month's EU ETS allowance price (EEX auctions; needs market_monthly fuel prices) |
| `thresholds` | `{}` | mapping | — | overrides of docs/checks.md thresholds, {check: {warn: x, fail: y}} |
| `resources` | `{}` | resources | — | compute budget (cpus, mem, time) for build and dispatch, sized by the survey |
| `decisions` | `[]` | list | — | ids of the decision records in force |
| `derived` | `{}` | mapping | — | country-dependent defaults computed by the tools |
<!-- /generated:profile-fields -->

## The local agent

`agent_config.toml` (copy [`agent_config.example.toml`](../agent_config.example.toml); it is
ignored by git, and `run_agent.py` warns if other users can read it):

| Key | Default | Meaning |
| --- | --- | --- |
| `[llm] base_url` | Anthropic's API | a gateway serving the same Messages API; the SDK sends the key as `Authorization: Bearer` |
| `[llm] api_key`, `api_key_env` | `ANTHROPIC_API_KEY` | the key itself, or the variable that holds it |
| `[llm] model` | `claude-opus-5-5` | |
| `[llm] effort` | `high` | `low` … `max`: how hard the model thinks per turn |
| `[llm] max_tokens` | 64000 | per streamed turn |
| `[llm] fallbacks` | `true` | server-side refusal fallback; set `false` if a gateway rejects it |
| `[llm] max_retries` | 4 | SDK retries on rate limits and server errors |
| `[paths] out`, `snapshots`, `pypsa_earth`, `countries` | as the site settings | passed to `cgd` as `CGD_*` variables |
| `[paths] python` | PyPSA-Earth's environment | the interpreter that runs `cgd` |
| `[human] name` | your login name | who approves records at the console |

See [agent.md](agent.md) for how the agent works and what it may do.
