# Brazil (BRA) build log

## 2026-11-18

Profile ported from country_networks/countries.json (the build of 2026-11-15). Every value equals the 2026-11-15 build's settings; non-defaults are in decisions/ and await a human's approval (`cgd approve`). The open issues listed at the end of docs/decisions.md still need decisions before publication.

## 2026-11-20T22:11:22+00:00

2026-11-20: D-RE-02 scale_to_ember recorded (wind/solar availability to Ember generation). New default D-HY-04 within_turbine_capacity (inflow a reservoir cannot pass moves to reservoirs with room). New checks C-PL-06 (imputed DateIn), C-DS-05 (fossil CO2), C-DS-06 (hydro spill). Evidence: omega_deferral_2020_2025/countries/QUALITY.md. The 2020-25 networks are being rebuilt with country_network.py (same fixes).

## 2026-11-23T17:46:01+00:00

2026-11-23: D-DM-05 scale_to_ember and D-PL-09 ember_generation recorded. Coal keeps PyPSA-Earth's uniform 35.6% efficiency (user's choice); flagged as a possible cause of misattributed coal CO2 and margins. Hydro scaling now counts turbine losses (efficiency_dispatch), so reservoir output matches Ember.

## 2026-11-24T04:03:16+00:00

Round 3 (country_networks, 2026-11-23): demand 1.00, bioenergy 1.00, hydro 1.01-1.03, wind 0.97-0.99, solar 1.00 of Ember; coal 26-28 TWh (Ember 13-24, runs at ~90%), gas 0.61-1.17, other fossil 0 (Ember 10-23 TWh); fossil CO2 0.71-0.85; spill 0; CCGT marginal in every hour (48.1-48.5 EUR/MWh): operating margin flat by construction.
