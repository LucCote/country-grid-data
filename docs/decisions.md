# Decision catalogue

Every choice that shapes a country's dataset. Each has an id, a default, the predefined
options, and what evidence justifies leaving the default. A non-default choice needs a
decision record (see `templates/decision_record.example.json`); a default needs none,
but the report still lists it.

"Seen in" points to the India/China/Brazil 2020–2025 build (`../country_networks/`).

## Weather (WX)

| Id | Decision | Default | Options | Leave the default when… | Seen in |
| --- | --- | --- | --- | --- | --- |
| D-WX-01 | Weather box | country bounds + 1°, on the 0.3° grid, including near-shore EEZ if offshore wind is modelled | manual box | islands or EEZ lie outside; the box must cover every bus region | China box extended to 15°N for the EEZ |
| D-WX-02 | Weather source | ERA5 from NCAR's S3 copy | Copernicus CDS | NCAR lacks a period | benchmarked against the CDS download: aggregate profiles match (see `cgd/weather.py`) |

## Grid (GR)

| Id | Decision | Default | Options | Leave the default when… | Seen in |
| --- | --- | --- | --- | --- | --- |
| D-GR-01 | Number of nodes | 50 | any; scale with country size | large countries lose meaning at 50 (check C-GR-03) | China 200 |
| D-GR-02 | HVDC converter buses | merge into the AC bus they connect to | keep (PyPSA-Earth default) | never seen a reason to keep | China 171 of 200 clusters were converters |
| D-GR-03 | Small isolated grids | merge into the backbone if < 2% of load (`s_threshold_fetch_isolated`) | keep as nodes; drop | a real island grid matters (e.g. an island province) | — |
| D-GR-04 | Anchor year (grid and clustering shared by all years) | first year | any year | a year's grid differs (recorded automatically) | 2020 |
| D-GR-05 | Grid vintage | today's OSM grid for all years | — (no historical topology yet) | — | limitation |
| D-GR-06 | Line thermal limit factor | PyPSA-Earth `s_max_pu` 0.7 | 0.5–1.0 | national N-1 practice documented | default kept |
| D-GR-07 | Cross-border trade | none (domestic only) | `ember_net_imports`: Ember's annual net imports (or exports) as a flat flow at `grid.import_buses`; `ember_net_trade_by_demand`: the same spread over all buses by demand | trade is a large share of supply or demand (Brazil–Paraguay via Itaipu; France exports ~10% of generation) | Western Europe 2019: 89 TWh net exports missing, French nuclear 345 vs 399 TWh |

## Demand (DM)

| Id | Decision | Default | Options | Leave the default when… | Seen in |
| --- | --- | --- | --- | --- | --- |
| D-DM-01 | Demand source | DemandCast hourly | national hourly data (e.g. grid operator) | an official hourly series exists | — |
| D-DM-02 | Spatial split | population 40% / GDP 60% of **GADM level 2** units | level 1; level 3; custom weights | C-DM-03 still flags remote nodes | level 1 put 4–10 GW on remote Chinese nodes |
| D-DM-03 | Hours missing at the end of the source | fill from the same hours of the 3 previous years | — | gap > 12 h (stop) | India 5 h, China 8 h of 2024 |
| D-DM-04 | Years beyond the source | previous year's profile, unscaled | scale to Ember annual demand | always worth considering; recorded either way | 2025 = 2024 |
| D-DM-05 | Annual level | as DemandCast | scale to Ember or national statistics | C-DM-01 deviation > 5% | India 2024 peak ~299 GW vs ~250 GW observed (open) |

## Power plants (PL)

| Id | Decision | Default | Options | Leave the default when… | Seen in |
| --- | --- | --- | --- | --- | --- |
| D-PL-01 | Which plants are in service | commissioned by the year, not retired before it | add status filters | the source lists planned plants without dates | — |
| D-PL-02 | Bio fuel types | relabel Solid Biomass / Biogas / Waste as Bioenergy | — | (always: otherwise PyPSA-Earth drops them) | Brazil 16 GW restored |
| D-PL-03 | Fuel contradicted by the plant's name | the name wins (coal, lignite, gas, nuclear words) | off | names are unreliable in that country | India: 189 GEO coal plants labelled oil |
| D-PL-04 | Duplicates across databases | drop a plant only in GEO/GPD/CARMA within 5 km of a GEM plant of the same fuel | radius; off | real distinct plants share sites (hydro cascades) | India 82 GW, China 89 GW dropped |
| D-PL-05 | Fleet totals | scale each fuel to Ember's capacity for the year; scale-up capped at 1.5× | other reference (national); no scaling; cap | Ember category differs from the model's (captive plants) | India "other fossil" gap 11 GW reported, not filled |
| D-PL-06 | Pumped storage | as matched | cap to national statistics | C-PL-04 | China ~81 GW vs ~31 GW real (open) |
| D-PL-07 | Plant availability (outages) | none (all capacity always available) | derate by fuel (forced-outage rates) | the study is about adequacy or shedding | open: explains why India never sheds |
| D-PL-08 | Plants without a commissioning year | keep powerplantmatching's filled-in date (PyPSA-Earth needs one) and flag it `DateIn_imputed` in powerplants.csv | `plants.imputed_date_min_plants` (how widely a fractional date must be shared) | always: the network does not use the dates; anything that uses vintages (build margins) must treat flagged plants as undated | India 2020 solar: 50 GW dated 2017.356, incl. Khavda (built 2023-24) |
| D-PL-09 | Biomass availability | full (cheapest fuel plant, so it runs flat out) | `ember_generation`: constant availability so available energy equals Ember's bioenergy generation | fuel supply is not a constraint | India, Brazil bioenergy 2.4–2.7× Ember; Brazil ran no coal or gas once hydro was fixed |

## Renewables (RE)

| Id | Decision | Default | Options | Leave the default when… | Seen in |
| --- | --- | --- | --- | --- | --- |
| D-RE-01 | Solar and wind capacity | IRENA for the year, then scaled to Ember's national totals | IRENA only; national | — | 2025 needed Ember (IRENA ends 2024) |
| D-RE-02 | Capacity factors | from the weather year as computed | scale availability so available energy on the network's capacity equals Ember generation | C-RE-02 deviation > 25% | Brazil wind ~21% vs ~40% real (open) |
| D-RE-03 | Offshore wind | included if the country has any | — | — | China only |

## Hydro (HY)

| Id | Decision | Default | Options | Leave the default when… | Seen in |
| --- | --- | --- | --- | --- | --- |
| D-HY-01 | Hydro energy | scale reservoir inflow + run-of-river each month to Ember monthly hydro generation | IRENA annual (PyPSA-Earth); national inflow data (e.g. Brazil ONS natural inflow energy) | measured inflows exist and hydro matters for the study | IRENA 2024 read as zero everywhere |
| D-HY-02 | IRENA normalization year (magnitudes before D-HY-01) | min(year, last year with IRENA generation) | — | — | 2023 |
| D-HY-03 | Reservoir storage hours | PyPSA-Earth default (6 h where unknown) | national reservoir data | seasonal storage matters | open |
| D-HY-04 | Where reservoir inflow goes | each month a reservoir keeps at most `hydro.turbine_share` (0.9) of what its turbines can pass; the excess and clipped run-of-river energy move to reservoirs with room (`within_turbine_capacity`) | `as_weather` (PyPSA-Earth's split by basin) | measured inflow per plant is available | India 2020: a 98 MW unit given 21.7 TWh; 25–50% of inflow spilled (C-DS-06) in India, China, Brazil |

## Dispatch (DS)

| Id | Decision | Default | Options | Leave the default when… | Seen in |
| --- | --- | --- | --- | --- | --- |
| D-DS-01 | Value of lost load | 10,000 per MWh | any | the study needs a specific value | — |
| D-DS-02 | Shedding target for line raising | zero network-caused shedding | real-world unserved share (calibrated mode, removed for now) | — | user choice 2026-11-17: shedding is mostly generation failure |
| D-DS-03 | Line raising | iterative: lines priced ≥ 10% of VoLL in shedding hours, +25% doubling to +100%, ≤ 15 rounds | thresholds; least line-km optimisation (small networks only) | raises look implausible (C-DS-03) | Thailand: 1 round |
| D-DS-04 | Solver | Gurobi barrier, no crossover | HiGHS IPM | no licence | — |
| D-DS-05 | Fuel and carbon costs | technology-data 2020 table (one 2010s fuel price, no carbon price) | `dispatch.fuel_prices: market_monthly` (Pink Sheet TTF gas, South African coal, Brent; ECB USD/EUR) and `dispatch.carbon_price: eu_ets_monthly` (EEX auction prices); lignite keeps technology-data's fuel cost | the country prices carbon, or fuel prices moved the merit order (Europe: always) | Western Europe 2019 without them: coal+lignite 406 vs 194 TWh, gas 79 vs 238 |

## Open issues in the current India/China/Brazil data

India demand level (D-DM-05); China pumped storage (D-PL-06), and pumped storage with no
storage hours in India and China; no outages (D-PL-07: gas never runs in India and China,
bioenergy and lignite run flat out); no imports (D-GR-07); Brazil bagasse seasonality
(bioenergy available all year). Each needs a decision before publication.
Coal efficiency is PyPSA-Earth's uniform 35.6% (and one emission factor) in every country and year;
national fleets differ (China ~40% net: 305.5 gce/kWh in 2020; India ~33% gross, CEA via CSE 2022-23).
Kept on purpose (user, 2026-11-23), but flagged: coal CO2 per MWh, and any marginal or build-margin
rate where coal is the marginal or cohort fuel, can be misattributed (China too high, India too low).
Decided 2026-11-23 (awaiting approval): D-DM-05 `scale_to_ember` and D-PL-09 `ember_generation` for
India, China and Brazil.
Decided 2026-11-20 (awaiting approval): D-RE-02 `scale_to_ember` for India, China and Brazil
(Brazil wind ~20% vs ~38%); D-HY-04 became the default (25-50% of inflow was spilled).
Decided 2026-11-24 for the Western Europe region (country_networks, user's choice): D-DS-05 `market_monthly` +
`eu_ets_monthly`, D-GR-07 net trade spread by demand, country by country. Still one efficiency per technology, so
every plant of a fuel costs the same (no merit order within coal or gas).
Western Europe result: switching between coal and gas is all or nothing (gas ~2x Ember in 2019-20 and 2023-25,
coal ~1.75x in 2022; fossil CO2 -29% to +36%). Accepted 2026-11-24 (user) rather than an efficiency spread by
vintage or must-run lignite; powerplantmatching has no coal or lignite efficiencies to draw on.
Known 2026-11-24, kept (user): D-HY-01 scales hydro to the sum of Ember's monthly series, which differs from
Ember's yearly figure (China 0.91-0.95, France 0.87-0.95, Switzerland 1.07-1.12, Brazil 1.02-1.04, India 0.996).
C-HY and C-DS checks against the yearly figure show the difference as a hydro gap. Alternative not taken:
monthly shape scaled to the yearly total.
Known 2026-11-29, kept (user): DemandCast (D-DM-01) has no public-holiday dip and repeats exact hourly values, so
the largest hours tie. Brazil 2020's Jan-Mar maximum, 96,694 MW at 1 January 19:00 UTC, ties 27 January; New
Year's Day is the year's second-highest day where real demand is among the lowest. Western Europe 2020 also has
1 January as its 4th-highest day (but its maximum, 21 January, is a working day). Peak timing read from these
profiles (deferral peak days, peak-hour credits) can land on a holiday. Alternative not taken: exclude national
holidays and break ties by the day's energy; or a national hourly series (D-DM-01).
Accepted 2026-11-23 (C-DS-06 warn, India 2020-2025): 14-17% of India's reservoir inflow still spills, all of
it with turbines at capacity, so hydro is 9-10% below Ember. ERA5's hourly runoff peaks in the afternoon
and is not routed, and monsoon floods outlast the 6 h reservoirs (D-HY-03 at default). Remedies if it
matters: daily-smoothed inflow (2020 excess above turbines 22.8 -> 14.2 TWh before storage) or D-HY-03
from national reservoir data.
