# Hand-entered national statistics

`national_statistics.csv` holds numbers no registered dataset provides, one per row, each
with its own source. Adding rows is adding data: a human approves them (playbook rule 7),
then `cgd sources fetch national_statistics --update` pins the new version.

| Column | Meaning |
| --- | --- |
| `iso3` | country |
| `year` | calendar year |
| `month` | 1–12 for monthly quantities, empty otherwise |
| `quantity` | one of the names below |
| `value` | the number, in the unit of the quantity |
| `source` | full citation (publisher, title, table, date) |
| `note` | optional |

| Quantity | Unit | Used by |
| --- | --- | --- |
| `peak_demand_gw` | GW | C-DM-02 |
| `annual_demand_twh` | TWh | C-DM-01, `demand.annual_level: scale_to_national` |
| `pumped_storage_gw` | GW | C-PL-04, `plants.pumped_storage: cap_to_reference` |
| `hydro_energy_twh` (monthly) | TWh | `hydro.energy_reference: national_monthly` |
| `capacity_gw:<Ember category>` (e.g. `capacity_gw:Coal`, `capacity_gw:Solar`) | GW | `plants.totals_reference: national`, `renewables.capacity_reference: national` |
