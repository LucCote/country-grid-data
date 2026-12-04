"""Reference numbers from pinned sources: Ember, IRENA coverage, national statistics.

Checks compare model numbers only with these, never with the network being checked.
Every reader names the snapshot it used, so the manifest can record it.
"""

from functools import cached_property

from . import sources

# powerplantmatching fuel type -> Ember's capacity category
FUEL_GROUP = {
    "Hard Coal": "Coal",
    "Lignite": "Coal",
    "CCGT": "Gas",
    "OCGT": "Gas",
    "Natural Gas": "Gas",
    "Oil": "Other fossil",
    "Nuclear": "Nuclear",
    "Bioenergy": "Bioenergy",
    "Hydro": "Hydro",
}
# PyPSA-Earth carrier -> Ember category (generation and capacity)
CARRIER_GROUP = {
    "coal": "Coal",
    "lignite": "Coal",
    "CCGT": "Gas",
    "OCGT": "Gas",
    "oil": "Other fossil",
    "nuclear": "Nuclear",
    "biomass": "Bioenergy",
    "hydro": "Hydro",
    "ror": "Hydro",
    "solar": "Solar",
    "onwind": "Wind",
    "offwind-ac": "Wind",
    "offwind-dc": "Wind",
    "geothermal": "Other renewables",
}
FIRM = ["coal", "lignite", "CCGT", "OCGT", "oil", "nuclear", "biomass", "geothermal"]


class References:
    """Reference data for one country, read from the pinned snapshots."""

    def __init__(self, iso3, lock=None):
        self.iso3, self.lock = iso3, lock
        self.used = {}  # source -> sha256, for manifests

    def _path(self, source, key="global"):
        path = sources.path_of(source, key, self.lock)
        self.used[source] = sources.current(source, key, self.lock)["files"][0]["sha256"]
        return path

    @cached_property
    def yearly(self):
        """Ember's yearly rows for this country."""
        import pandas as pd

        cols = ["ISO 3 code", "Year", "Electricity source", "Is aggregated source", "Generation (TWh)", "Capacity (GW)"]
        data = pd.read_csv(self._path("ember_yearly"), usecols=cols)
        return data[data["ISO 3 code"] == self.iso3]

    @cached_property
    def monthly(self):
        """Ember's monthly rows for this country."""
        import pandas as pd

        cols = ["ISO 3 code", "Date", "Electricity source", "Generation (TWh)"]
        data = pd.read_csv(self._path("ember_monthly"), usecols=cols)
        data = data[data["ISO 3 code"] == self.iso3].copy()
        data["Date"] = pd.to_datetime(data["Date"])
        return data

    def _sources(self, year, column):
        d = self.yearly
        d = d[(d.Year == year) & ~d["Is aggregated source"].astype(bool) & d[column].notna()]
        return d.set_index("Electricity source")[column].to_dict()

    def capacity(self, year):
        """Ember's capacity (GW) by category for the year, or the latest year before it: (dict, year)."""
        d = self.yearly
        d = d[~d["Is aggregated source"].astype(bool) & d["Capacity (GW)"].notna() & (d.Year <= year)]
        if d.empty:
            raise ValueError(f"Ember has no capacity data for {self.iso3} up to {year}")
        used = int(d.Year.max())
        return self._sources(used, "Capacity (GW)"), used

    def capacity_in(self, year):
        """Ember's capacity (GW) by category for exactly this year (empty if missing)."""
        return self._sources(year, "Capacity (GW)")

    def capacity_factor(self, year, source):
        """Ember generation / mean capacity of this and the previous year (capacity is year-end)."""
        gen = self.generation(year).get(source)
        caps = [c for c in (self.capacity_in(year).get(source), self.capacity_in(year - 1).get(source)) if c]
        if gen is None or not caps:
            return None
        hours = 8784 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 8760
        return gen * 1e3 / (sum(caps) / len(caps) * hours)

    def generation(self, year):
        """Ember's generation (TWh) by category; empty dict if Ember lacks the year."""
        gen = self._sources(year, "Generation (TWh)")
        gen.pop("Net imports", None)
        return gen

    def fossil_emissions_mt(self, year):
        """Ember's CO2 from coal, gas and other fossil generation (Mt), or None if Ember lacks the year."""
        d = self.yearly
        rows = d[(d.Year == year) & d["Electricity source"].isin(["Coal", "Gas", "Other fossil"])]
        if "Emissions (MtCO2e)" not in d or rows.empty or rows["Emissions (MtCO2e)"].isna().all():
            return None
        return float(rows["Emissions (MtCO2e)"].sum())

    def _aggregate(self, year, name):
        d = self.yearly
        row = d[(d.Year == year) & (d["Electricity source"] == name)]
        return float(row["Generation (TWh)"].iloc[0]) if len(row) and row["Generation (TWh)"].notna().iloc[0] else None

    def demand_twh(self, year):
        """Ember's annual demand (TWh), or None."""
        return self._aggregate(year, "Demand")

    def net_imports_twh(self, year):
        """Ember's annual net imports (TWh; negative: net exports), or None."""
        d = self.yearly
        row = d[(d.Year == year) & (d["Electricity source"] == "Net imports")]
        return float(row["Generation (TWh)"].iloc[0]) if len(row) else None

    def hydro_monthly_twh(self, year):
        """Ember's monthly hydro generation (Series indexed 1..12), or None if incomplete."""
        d = self.monthly
        d = d[(d["Electricity source"] == "Hydro") & (d.Date.dt.year == year)]
        series = d.set_index(d.Date.dt.month)["Generation (TWh)"].sort_index()
        return series if len(series) == 12 and series.notna().all() else None

    @cached_property
    def national_table(self):
        """Hand-entered national statistics for this country (may be empty)."""
        import pandas as pd

        try:
            table = pd.read_csv(self._path("national_statistics"))
        except sources.SourceError:
            return pd.DataFrame(columns=["iso3", "year", "month", "quantity", "value", "source"])
        return table[table.iso3 == self.iso3]

    def national(self, quantity, year, month=None):
        """(value, source text) of a hand-entered national statistic, or None."""
        t = self.national_table
        rows = t[(t.quantity == quantity) & (t.year == year)]
        rows = rows[rows.month == month] if month is not None else rows[rows.month.isna()]
        return (float(rows.value.iloc[-1]), str(rows.source.iloc[-1])) if len(rows) else None

    def national_monthly(self, quantity, year):
        """A monthly national statistic as a Series indexed 1..12, or None if incomplete."""
        import pandas as pd

        values = {m: self.national(quantity, year, m) for m in range(1, 13)}
        if any(v is None for v in values.values()):
            return None
        return pd.Series({m: v[0] for m, v in values.items()})


def coverage(source, field):
    """A coverage fact from the registry, e.g. coverage('demandcast', 'last_year') -> 2024."""
    return sources.spec(source).get("coverage", {}).get(field)


def demand_last_year():
    """The last year DemandCast covers (from the registry)."""
    return coverage("demandcast", "last_year")


def irena_capacity_last_year():
    """The last year of IRENA capacity statistics (from the registry)."""
    return coverage("irena_statistics", "capacity_last_year")


def irena_generation_last_year():
    """The last year of IRENA generation statistics (from the registry)."""
    return coverage("irena_statistics", "generation_last_year")
