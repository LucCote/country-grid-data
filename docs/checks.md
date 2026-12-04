# Check catalogue

Each check runs automatically at the end of its stage and returns pass / warn / fail
with the model value, the reference value and the threshold. Thresholds are starting
points, set from what separated real problems from noise in India, China and Brazil;
a country profile may tighten or loosen them, and that change is a decision.

| Check | Compares | Warn | Fail | Addressed by | Would have caught |
| --- | --- | --- | --- | --- | --- |
| **Weather** |||||
| C-WX-01 | cutout: every hour of the year, every atlite variable, requested grid | — | anything missing | rerun weather | — |
| C-WX-02 | cutout covers every bus region of the country (and EEZ if offshore) | < 100% | < 98% | D-WX-01 | — |
| **Grid** |||||
| C-GR-01 | connected parts of the grid, counting lines and links | > 1 with load | a part with load and no generation | D-GR-02, D-GR-03 | China 172 parts (171 converter buses) |
| C-GR-02 | DC (converter) buses left before clustering | > 0 | — | D-GR-02 | China |
| C-GR-03 | nodes the AC backbone gets after clustering, vs. requested | < 90% | < 50% | D-GR-01–03 | China 200 → ~29 |
| C-GR-04 | total line capacity (GW·km) vs. the anchor year | ≠ (grid should be identical) | — | D-GR-04 | — |
| **Demand** |||||
| C-DM-01 | annual demand vs. Ember (and national statistics if registered) | ±5% | ±15% | D-DM-04, D-DM-05 | — |
| C-DM-02 | peak demand vs. reported national peak | ±10% | ±25% | D-DM-05 | India 2024 ~299 vs ~250 GW |
| C-DM-03 | each node's load share vs. its share of population (WorldPop inside its region) | ratio > 3 | ratio > 10 | D-DM-02 | Western Sichuan, northern Heilongjiang |
| C-DM-04 | every hour has positive demand; no zero tail | — | any zero hour | D-DM-03 | DemandCast 2024 tail |
| **Power plants** |||||
| C-PL-01 | capacity by fuel vs. Ember, after cleanup | ±10% | ±30% | D-PL-03–05 | India "oil" 61 GW vs Ember 17 GW |
| C-PL-02 | capacity only in old databases (GEO/GPD/CARMA), by fuel | > 10% of a fuel | > 30% | D-PL-04 | India |
| C-PL-03 | plant capacity lost between the plant list and the network (unknown carriers) | > 1 GW | > 5% of a fuel | D-PL-02 | all bioenergy dropped |
| C-PL-04 | pumped storage capacity vs. national statistics or IHA | ±25% | ±100% | D-PL-06 | China ~81 vs ~31 GW |
| C-PL-05 | firm capacity margin: (firm capacity − peak) / peak | < 5% or > 60% | < −10% | D-PL-05, D-PL-07, D-DM-05 | India ~55% margin, no shedding possible |
| C-PL-06 | capacity whose commissioning year powerplantmatching filled in (flagged `DateIn_imputed`), by fuel | > 10% of a fuel | — | D-PL-08 | India 2020: 56% of solar, 47% of wind; China 56% / 41% |
| **Renewables** |||||
| C-RE-01 | solar and wind capacity vs. Ember | ±5% | ±20% | D-RE-01 | — |
| C-RE-02 | annual capacity factor (available energy / capacity) vs. Ember generation / capacity | ±25% | ±50% | D-RE-02 | Brazil wind 21% vs ~40% |
| **Hydro** |||||
| C-HY-01 | hydro energy (inflow + run-of-river) is positive in every month | — | any month zero | D-HY-01, D-HY-02 | IRENA 2024 zero hydro |
| C-HY-02 | annual hydro energy vs. Ember hydro generation, before scaling | ±20% | ±50% | D-HY-01 | — |
| C-HY-03 | run-of-river energy lost to the 100% availability cap after scaling | > 2% | > 10% | D-HY-01 | Brazil 2023: 1.65 TWh |
| **Dispatch** |||||
| C-DS-01 | generation by fuel in the dispatch vs. Ember generation | ±20% for a fuel > 5% of supply | ±50% | D-PL-*, D-RE-02, D-DS-05 | — |
| C-DS-02 | shedding left and why (line raising's stop reason) | any left | > 1% of demand | D-PL-07, D-DM-05, D-HY-01 | Brazil 2024 26% (no hydro) |
| C-DS-03 | line raising: largest raise (×) and total GW·km added | any line > 5× | any line > 20× | D-DM-02, D-DS-03 | Chinese remote nodes (needed ~6×) |
| C-DS-04 | solver status, solve time and memory vs. the dispatch's compute budget | > 70% of budget | out of memory / time | profile resources | China out of memory at 96 GB |
| C-DS-05 | dispatch CO2 (output / efficiency × carrier factor) vs. Ember fossil CO2 | ±10% | ±25% | D-HY-01, D-HY-03, D-RE-02, D-PL-07, D-DS-05 | China +13–19% (hydro short, coal fills) |
| C-DS-06 | reservoir inflow spilled in the dispatch, share of inflow | > 5% | > 20% | D-HY-01, D-HY-03 | India 25–45%, China ~22%, Brazil 38–50% |

## Thresholds and mappings as the code has them

Generated from `cgd/checks/__init__.py` (`python -m cgd.docgen`); the test suite fails if this
table and the code disagree. Relative checks compare |model / reference − 1|.

<!-- generated:check-thresholds -->
| Check | Warn | Fail | Addressed by |
| --- | --- | --- | --- |
| C-WX-01 | — | 0 | — |
| C-WX-02 | 1.0 | 0.98 | D-WX-01 |
| C-GR-01 | 1 | — | D-GR-02, D-GR-03 |
| C-GR-02 | 0 | — | D-GR-02 |
| C-GR-03 | 0.9 | 0.5 | D-GR-01, D-GR-02, D-GR-03 |
| C-GR-04 | 1e-06 | — | D-GR-04 |
| C-DM-01 | 0.05 | 0.15 | D-DM-04, D-DM-05 |
| C-DM-02 | 0.1 | 0.25 | D-DM-05 |
| C-DM-03 | 3.0 | 10.0 | D-DM-02 |
| C-DM-04 | — | 0 | D-DM-03 |
| C-PL-01 | 0.1 | 0.3 | D-PL-03, D-PL-04, D-PL-05 |
| C-PL-02 | 0.1 | 0.3 | D-PL-04 |
| C-PL-03 | 1.0 | 0.05 | D-PL-02 |
| C-PL-04 | 0.25 | 1.0 | D-PL-06 |
| C-PL-05 | [0.05, 0.6] | -0.1 | D-PL-05, D-PL-07, D-DM-05 |
| C-PL-06 | 0.1 | — | D-PL-08 |
| C-RE-01 | 0.05 | 0.2 | D-RE-01 |
| C-RE-02 | 0.25 | 0.5 | D-RE-02 |
| C-HY-01 | — | 0 | D-HY-01, D-HY-02 |
| C-HY-02 | 0.2 | 0.5 | D-HY-01 |
| C-HY-03 | 0.02 | 0.1 | D-HY-01 |
| C-DS-01 | 0.2 | 0.5 | D-PL-05, D-PL-07, D-PL-09, D-RE-02, D-DS-05 |
| C-DS-02 | 0.0 | 0.01 | D-PL-07, D-DM-05, D-HY-01 |
| C-DS-03 | 5.0 | 20.0 | D-DM-02, D-DS-03 |
| C-DS-04 | 0.7 | 1.0 | — |
| C-DS-05 | 0.1 | 0.25 | D-HY-01, D-HY-03, D-RE-02, D-PL-07, D-DS-05 |
| C-DS-06 | 0.05 | 0.2 | D-HY-01, D-HY-03 |
<!-- /generated:check-thresholds -->

## Where each check runs

Most checks run at the end of their family's stage. Some need a later artifact:
C-WX-02 runs in `grid` and `network` (it needs bus regions); C-GR-01..04, C-DM-03 and
C-PL-03 run in `network` (they need the clustered network); C-PL-04 and C-PL-05 run in
`assemble` (the final network).

**Default calibrations never hide a discrepancy.** Where the default pipeline scales a quantity
to the very reference a check compares with, the check judges the value *before* that scaling:
C-PL-01 (fleet totals before D-PL-05's scaling) and C-HY-02 (hydro energy before D-HY-01's).
Where the fix is a non-default option that a decision record justifies, the check judges what
leaves the stage (C-DM-01, C-DM-02, C-RE-02), and the record holds the evidence. C-RE-01 judges
the final capacity: it fails when the default scaling could not apply (a missing carrier, or `irena_only`).

A check without a registered reference (e.g. C-DM-02 without a national peak) is a warning,
so it is answered explicitly: register the number in `cgd/sources/manual/national_statistics.csv`
or accept it.

## Writing a check

A check is a pure function of plain numbers in `cgd/checks/<family>.py`, e.g.
`check_peak(model_gw, reported_gw, th) -> CheckResult`, under 40 lines, with a docstring
that states what is compared, why, and which decisions address it. Its stage computes the
numbers from the network and from `cgd/references.py`; `th` is `checks.limits(profile, id)`
(the defaults in `cgd/checks/__init__.py`, which match the table above, plus the profile's
override). Each check has a unit test with a passing and a failing example
(`tests/test_checks.py`, which also holds the Phase 3 fixtures). References come only from
the source registry, never from the network being checked.
