# Checks and their remedies

Each check compares a model number with an independent reference and returns pass, warn
or fail. The thresholds below are the defaults; a profile may override one under
`thresholds:`, and that override is itself a decision. "Remedies" are profile options
(`path: value`) to change through a decision record, or the action to take.

General answers, for any check:

* **Missing reference** (C-DM-02, C-PL-04 without a registered statistic): the check warns.
  A human adds the number to `cgd/sources/manual/national_statistics.csv`, or you accept the warning.
* **Expected and explained:** accept it (`cgd accept`) with the reason and the numbers.
* **A failure you cannot fix:** waive it (`cgd accept --waive`) and ask the human to approve.

## Weather

| Check | Compares | Warn / fail | Remedies |
| --- | --- | --- | --- |
| C-WX-01 | the cutout has every hour, every atlite variable, every grid cell | — / anything missing | rerun the weather stage; `weather.source: copernicus_cds` (D-WX-02) |
| C-WX-02 | share of the bus regions' area inside the weather box (runs in grid and network) | < 100% / < 98% | `weather.box` (D-WX-01): enlarge to cover islands or offshore sites |

## Grid

| Check | Compares | Warn / fail | Remedies |
| --- | --- | --- | --- |
| C-GR-01 | connected parts of the grid (lines and links) | > 1 part with load / a part with load and no generation | `grid.merge_converter_buses: true` (D-GR-02); `grid.isolated_grids: merge \| keep \| drop`, `grid.merge_isolated_below_load_share` (D-GR-03) |
| C-GR-02 | DC converter buses left before clustering | > 0 / — | `grid.merge_converter_buses: true` (D-GR-02) |
| C-GR-03 | AC nodes after clustering vs requested | < 90% / < 50% | `grid.nodes` (D-GR-01); D-GR-02; D-GR-03 |
| C-GR-04 | line GW·km vs the anchor year | any difference / — | `anchor_year` (D-GR-04); the stage summary says why a year fell back to its own clustering |

## Demand

| Check | Compares | Warn / fail | Remedies |
| --- | --- | --- | --- |
| C-DM-01 | annual demand vs Ember (and national statistics if registered) | ±5% / ±15% | `demand.annual_level: scale_to_ember \| scale_to_national` (D-DM-05); `demand.beyond_source: scale_to_ember` (D-DM-04); `demand.source: national_hourly` with `demand.national_source` (D-DM-01) |
| C-DM-02 | peak demand vs the registered national peak | ±10% / ±25% | register the peak (human); D-DM-05; D-DM-01 |
| C-DM-03 | each node's share of load ÷ its share of population (nodes above 1% of load; runs in network) | ratio > 3 / > 10 | `demand.gadm_level: 1 \| 2 \| 3` (D-DM-02) |
| C-DM-04 | hours with zero or negative demand | — / any | `demand.max_tail_gap_hours` (D-DM-03); a longer gap stops the build |

## Power plants

| Check | Compares | Warn / fail | Remedies |
| --- | --- | --- | --- |
| C-PL-01 | capacity by fuel vs Ember, **before** the Ember scaling | ±10% / ±30% | `plants.fuel_from_name` (D-PL-03); `plants.duplicate_km` (D-PL-04); `plants.totals_reference: ember \| national \| none`, `plants.max_scale_up` (D-PL-05); `plants.status_filter` (D-PL-01) |
| C-PL-02 | share of a fuel listed only in GEO, GPD or CARMA | > 10% / > 30% | `plants.duplicate_km` (D-PL-04); D-PL-03 |
| C-PL-03 | capacity lost between the plant list and the network (runs in network) | > 1 GW / > 5% of a fuel | `plants.relabel_bio: true` (D-PL-02); another unknown carrier needs a proposal |
| C-PL-04 | pumped storage vs national statistics or IHA (runs in assemble) | ±25% / ±100% | `plants.pumped_storage: cap_to_reference` (D-PL-06), with `pumped_storage_gw` registered |
| C-PL-05 | firm margin (firm capacity − peak) ÷ peak (runs in assemble) | < 5% or > 60% / < −10% | `plants.outages: derate_by_fuel` with `plants.forced_outage_rates` (D-PL-07); D-PL-05; D-DM-05 |
| C-PL-06 | share of a fuel whose commissioning year was filled in (`DateIn_imputed`) | > 10% / — | `plants.imputed_date_min_plants` (D-PL-08); always tell the human: vintage-based uses must treat flagged plants as undated |

## Renewables

| Check | Compares | Warn / fail | Remedies |
| --- | --- | --- | --- |
| C-RE-01 | final solar and wind capacity vs Ember | ±5% / ±20% | `renewables.capacity_reference: ember \| irena_only \| national` (D-RE-01); `renewables.carriers` (D-RE-03) |
| C-RE-02 | capacity factor (available energy ÷ capacity) vs Ember generation ÷ capacity | ±25% / ±50% | `renewables.capacity_factors: scale_to_ember` (D-RE-02) |

## Hydro

| Check | Compares | Warn / fail | Remedies |
| --- | --- | --- | --- |
| C-HY-01 | hydro energy (inflow + run-of-river) is positive every month | — / any dry month | `hydro.irena_normalization_year` (D-HY-02); `hydro.energy_reference` (D-HY-01) |
| C-HY-02 | annual hydro energy vs Ember hydro generation, **before** scaling | ±20% / ±50% | `hydro.energy_reference: ember_monthly \| irena_annual \| national_monthly` (D-HY-01) |
| C-HY-03 | run-of-river energy lost to the 100% availability cap after scaling | > 2% / > 10% | `hydro.inflow_placement: within_turbine_capacity` (D-HY-04); D-HY-01 |

## Dispatch

| Check | Compares | Warn / fail | Remedies |
| --- | --- | --- | --- |
| C-DS-01 | generation by fuel vs Ember, fuels above 5% of supply | ±20% / ±50% | usually upstream: D-RE-02, D-HY-01/03/04, D-PL-05, D-PL-07; `plants.bioenergy_availability: ember_generation` (D-PL-09); `dispatch.fuel_prices`, `dispatch.carbon_price`, `dispatch.cost_year` (D-DS-05); `grid.cross_border` (D-GR-07) |
| C-DS-02 | shedding left after line raising, and why raising stopped | any / > 1% of demand | D-PL-07, D-DM-05, D-HY-01; `dispatch.voll` (D-DS-01); accepting > 1% needs the human |
| C-DS-03 | largest line raise (× original) and GW·km added | > 5× / > 20× | `demand.gadm_level` (D-DM-02); `dispatch.line_raising.price_share`, `.first_step`, `.max_rounds` (D-DS-03) |
| C-DS-04 | solver status, peak memory and run time vs the dispatch's compute budget | > 70% / error or limit | `resources.dispatch` in the profile (sizing, not a decision); `dispatch.solver: highs` (D-DS-04) |
| C-DS-05 | dispatch CO2 vs Ember's fossil CO2 | ±10% / ±25% | as C-DS-01; most often hydro short and coal filling (D-HY-01, D-HY-03, D-HY-04) or missing fuel and carbon prices (D-DS-05) |
| C-DS-06 | reservoir inflow spilled, as a share of inflow | > 5% / > 20% | `hydro.inflow_placement`, `hydro.turbine_share` (D-HY-04); `hydro.reservoir_hours` (D-HY-03) |

## Options the catalogue names but the code does not implement

Choosing one of these means writing a proposal (`cgd propose`) and stopping: custom
population/GDP weights for the demand split (D-DM-02), least line-km optimisation (D-DS-03),
calibrated real-world shedding (D-DS-02), per-plant measured inflows (D-HY-04), per-plant
reservoir sizes (D-HY-03; only one default-hours value exists), historical grid topology (D-GR-05).
