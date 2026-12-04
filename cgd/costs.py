"""Generator costs from market prices (D-DS-05): monthly fuel prices and, optionally, the EU ETS price.

PyPSA-Earth's marginal cost is VOM + fuel / efficiency with technology-data's single fuel price
(a 2010s IEA figure) in every year, and no carbon price. Coal (30 EUR/MWh) therefore always runs
before CCGT (49), whatever the year. With `dispatch.fuel_prices: market_monthly` each fossil
generator's cost becomes hourly (constant within a month):

    VOM + (fuel price of the month + EUA price of the month x tCO2 per MWh of fuel) / efficiency

Coal pays the South African price (Richards Bay, close to API2 Rotterdam), gas Europe's TTF, oil
Brent (World Bank Pink Sheet, nominal USD, converted with the ECB's monthly USD/EUR rate).
Lignite is not traded: it keeps technology-data's fuel cost and pays the carbon price. The EUA
price (`dispatch.carbon_price: eu_ets_monthly`) is the mean clearing price of the month's EU
auctions on EEX. VOM is what the network's cost leaves after technology-data's fuel cost, checked
against the table's VOM row.

Unit conversions: 1 mmbtu = 0.293071 MWh; 1 t of 6,000 kcal/kg coal = 6.978 MWh; 1 bbl = 1.7 MWh.
The same logic is in country_networks/market_prices.py and country_network.py (set_market_costs).
"""

import io
import zipfile
from pathlib import Path

MWH_PER_MMBTU = 0.293071
MWH_PER_T_COAL = 6.978
MWH_PER_BBL = 1.7
PINK = {"gas": "Natural gas, Europe", "coal": "Coal, South African", "oil": "Crude oil, Brent"}
PER_MWH = {"gas": 1 / MWH_PER_MMBTU, "coal": 1 / MWH_PER_T_COAL, "oil": 1 / MWH_PER_BBL}
MARKET_FUEL = {"coal": "coal", "lignite": None, "CCGT": "gas", "OCGT": "gas", "oil": "oil"}  # None: not traded
COST_FUEL_KEY = {"CCGT": "gas", "OCGT": "gas"}  # technology-data row
SOURCES = ("worldbank_pink_sheet", "ecb_usd_per_eur", "eex_eua_auctions")


def pink_sheet(path):
    """{fuel: monthly nominal-USD Series} from the Pink Sheet's "Monthly Prices" sheet."""
    import pandas as pd

    raw = pd.read_excel(path, sheet_name="Monthly Prices", header=None)
    names = raw.iloc[4].astype(str).str.replace("*", "", regex=False).str.strip()
    rows = raw.iloc[6:]
    months = pd.PeriodIndex(rows[0].astype(str).str.replace("M", "-"), freq="M")
    out = {}
    for fuel, name in PINK.items():
        col = [i for i, n in names.items() if n == name]
        if len(col) != 1:
            raise ValueError(f"Pink Sheet column {name!r} not found once: {col}")
        out[fuel] = pd.Series(pd.to_numeric(rows[col[0]], errors="coerce").to_numpy(), index=months)
    return out


def ecb_usd_per_eur(path):
    """The ECB's monthly USD/EUR reference rate (USD per EUR), from the pinned snapshot."""
    import pandas as pd

    raw = pd.read_csv(path)
    return pd.Series(raw.OBS_VALUE.to_numpy(float), index=pd.PeriodIndex(raw.TIME_PERIOD, freq="M"))


def auction_table(raw):
    """(date, price, contract) of the successful auctions in one EEX yearly report sheet."""
    import pandas as pd

    header = raw.index[(raw.astype(str).apply(lambda c: c.str.strip()) == "Date").any(axis=1)][0]
    table = raw.iloc[header + 1 :].copy()
    table.columns = raw.iloc[header].astype(str).str.strip()
    price = [c for c in table.columns if c.startswith("Auction Price")][0]
    table = table[pd.to_datetime(table.Date, errors="coerce").notna()]
    if "Status" in table:
        table = table[table.Status.astype(str).str.strip().str.lower() == "successful"]
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(table.Date),
            "price": pd.to_numeric(table[price], errors="coerce"),
            "contract": table.Contract.astype(str),
        }
    ).dropna(subset=["price"])
    return out[~out.contract.str.startswith(("EAA", "EUAA"))]  # aviation allowances excluded


def eex_auctions(path, first_year=2018):
    """Every EU allowance auction from the EEX archive (a .zip of yearly reports, or a folder of them)."""
    import pandas as pd

    frames = []
    if Path(path).is_dir():
        members = [(p.name, p.read_bytes()) for p in sorted(Path(path).rglob("*auction-report-*-data.xls*"))]
    else:
        with zipfile.ZipFile(path) as z:
            members = [
                (Path(m).name, z.read(m)) for m in sorted(z.namelist()) if "auction-report-" in m and ".xls" in m
            ]
    for name, data in members:
        if int(name.split("-")[-2]) < first_year:
            continue
        raw = pd.read_excel(io.BytesIO(data), sheet_name="Primary Market Auction", header=None)
        frames.append(auction_table(raw))
    return pd.concat(frames)


def monthly_prices(pink, ecb, eex, first, last):
    """Monthly EUR per MWh of fuel (gas, coal, oil) and EUR per tCO2 (eua), `first`..`last` ("YYYY-MM")."""
    import pandas as pd

    usd, fx, auctions = pink_sheet(pink), ecb_usd_per_eur(ecb), eex_auctions(eex)
    months = pd.period_range(first, last, freq="M")
    table = pd.DataFrame(index=months)
    for fuel in PINK:
        table[f"{fuel}_eur_per_mwh_th"] = usd[fuel].reindex(months) * PER_MWH[fuel] / fx.reindex(months)
    table["eua_eur_per_t"] = auctions.groupby(auctions.date.dt.to_period("M")).price.mean().reindex(months)
    if table.isna().any().any():
        raise ValueError(f"prices missing for {list(table.index[table.isna().any(axis=1)].astype(str))}")
    return table


def pinned_prices(year):
    """The year's monthly prices from the pinned sources (`cgd sources fetch` each of SOURCES)."""
    from . import sources

    return monthly_prices(
        sources.path_of("worldbank_pink_sheet"),
        sources.path_of("ecb_usd_per_eur"),
        sources.path_of("eex_eua_auctions"),
        f"{year}-01",
        f"{year}-12",
    )


def set_market_costs(n, prices, costs, carbon=True):
    """Hourly marginal costs of the fossil generators from monthly `prices` (see monthly_prices).

    `costs`: technology-data values indexed by (technology, parameter). Returns a record by carrier."""
    import numpy as np
    import pandas as pd

    months = n.snapshots.to_period("M")
    missing = sorted(set(months) - set(prices.index))
    if missing:
        raise ValueError(f"no prices for {[str(m) for m in missing[:3]]}")
    eua = prices.eua_eur_per_t.reindex(months).to_numpy() if carbon else np.zeros(len(months))
    record, columns = {}, {}
    for carrier, fuel in MARKET_FUEL.items():
        gens = n.generators.index[n.generators.carrier == carrier]
        if not len(gens):
            continue
        eff = n.generators.efficiency[gens].to_numpy()
        fuel_old = float(costs.loc[(COST_FUEL_KEY.get(carrier, carrier), "fuel")])
        vom = n.generators.marginal_cost[gens].to_numpy() - fuel_old / eff
        table_vom = float(costs.loc[(carrier, "VOM")]) if (carrier, "VOM") in costs.index else None
        if table_vom is not None and np.abs(vom - table_vom).max() > 0.05:
            raise ValueError(
                f"{carrier}: network cost minus fuel/efficiency ({vom.min():.2f}) is not the VOM ({table_vom:.2f})"
            )
        fuel_price = (
            prices[f"{fuel}_eur_per_mwh_th"].reindex(months).to_numpy() if fuel else np.full(len(months), fuel_old)
        )
        co2 = float(n.carriers.co2_emissions.get(carrier, 0.0)) if carrier in n.carriers.index else 0.0
        cost = vom[None, :] + (fuel_price[:, None] + eua[:, None] * co2) / eff[None, :]
        columns.update({g: cost[:, i] for i, g in enumerate(gens)})
        n.generators.loc[gens, "marginal_cost"] = cost.mean(axis=0)
        monthly = pd.Series(cost[:, 0], index=months).groupby(level=0).mean()
        record[carrier] = {
            "fuel": fuel or "technology-data (not traded)",
            "efficiency": round(float(eff.mean()), 3),
            "vom": round(float(vom.mean()), 3),
            "tco2_per_mwh_fuel": co2,
            "eur_per_mwh_mean": round(float(cost.mean()), 2),
            "eur_per_mwh_min_month": round(float(monthly.min()), 2),
            "eur_per_mwh_max_month": round(float(monthly.max()), 2),
            "before_eur_per_mwh": round(float((vom + fuel_old / eff).mean()), 2),
        }
    if columns:
        varying = pd.DataFrame(columns, index=n.snapshots)
        n.generators_t.marginal_cost = pd.concat(
            [n.generators_t.marginal_cost.drop(columns=varying.columns, errors="ignore"), varying], axis=1
        )
    return {
        "carbon_price": "EU ETS monthly (EEX auctions)" if carbon else "none",
        "eua_eur_per_t_mean": round(float(eua.mean()), 2),
        "by_carrier": record,
    }


def read_costs(path):
    """technology-data's costs CSV as a Series indexed by (technology, parameter)."""
    import pandas as pd

    return pd.read_csv(path, index_col=[0, 1])["value"]
