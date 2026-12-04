"""Stage code on small synthetic inputs: the PyPSA-Earth config, the network-level stages run
for real through the runner (renewables -> hydro -> assemble -> dispatch with HiGHS), and the
helpers behind the grid, demand, weather and network checks."""

import json

import numpy as np
import pandas as pd
import pytest
from test_runner_sources import fake_stage

from conftest import record, write_profile


def brazil_like(year=2021):
    """A 4-bus, full-year network with every carrier the stages touch."""
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", inclusive="left", freq="h"))
    rng = np.random.default_rng(3)
    t = np.arange(len(n.snapshots))
    for i, (x, y) in enumerate([(-47, -15), (-43, -22), (-46, -23), (-60, -3)]):
        n.add("Bus", f"BR{i}", x=x, y=y, carrier="AC", v_nom=500)
    for a, b, s in [(0, 1, 4000), (1, 2, 6000), (0, 3, 1500)]:
        n.add("Line", f"L{a}{b}", bus0=f"BR{a}", bus1=f"BR{b}", s_nom=s, x=0.05, r=0.005, length=900, s_max_pu=0.7)
    base = 7000 + 1500 * np.sin(2 * np.pi * t / 24)
    for i, share in enumerate([0.25, 0.35, 0.3, 0.1]):
        n.add("Load", f"BR{i}", bus=f"BR{i}", p_set=pd.Series(base * share, index=n.snapshots))
    for name, bus, carrier, p_nom, cost in [
        ("coal", 1, "coal", 1500, 30),
        ("gas", 2, "CCGT", 5000, 60),
        ("bio", 0, "biomass", 1500, 20),
        ("nuke", 2, "nuclear", 1900, 10),
    ]:
        n.add("Generator", name, bus=f"BR{bus}", carrier=carrier, p_nom=p_nom, marginal_cost=cost)
    solar = np.clip(np.sin(2 * np.pi * (t % 24 - 6) / 24), 0, None) * 0.8
    for name, bus, carrier, p_nom, pu in [
        ("sol", 0, "solar", 500.0, solar),
        ("wind", 3, "onwind", 1500.0, rng.uniform(0.05, 0.5, len(t))),
        ("ror", 1, "ror", 1000.0, rng.uniform(0.2, 0.7, len(t))),
    ]:
        n.add(
            "Generator",
            name,
            bus=f"BR{bus}",
            carrier=carrier,
            p_nom=p_nom,
            p_nom_max=p_nom,
            p_max_pu=pd.Series(pu, index=n.snapshots),
        )
    n.add(
        "StorageUnit",
        "dam",
        bus="BR3",
        carrier="hydro",
        p_nom=6000,
        max_hours=6,
        efficiency_dispatch=0.9,
        inflow=pd.Series(rng.uniform(2000, 6000, len(t)), index=n.snapshots),
    )
    n.add("StorageUnit", "phs", bus="BR2", carrier="PHS", p_nom=200, max_hours=6)
    n.buses["country"] = "BR"  # a PyPSA-Earth column
    return n


def complete_upstream(env, monkeypatch, year, network):
    """Fake the PyPSA-Earth stages; put a synthetic network where the network stage writes."""
    from cgd import runner
    from cgd.types import Paths

    for stage in ["weather", "grid", "demand", "plants", "network"]:
        fake_stage(monkeypatch, stage)
        assert runner.run_stage(env, "BRA", year, stage)[0] == 0
    out = Paths(env, "BRA", year).stage_network("network")
    network.export_to_netcdf(out)


def test_network_stages_run_for_real(env, ember, monkeypatch):
    from cgd import runner

    pytest.importorskip("highspy")
    write_profile(
        env,
        years=(2021,),
        dispatch__solver="highs",
        decisions=["D-DS-04"],
        resources={"dispatch": {"cpus": 2, "mem": "8G", "time": "01:00:00"}},
    )
    from cgd import decisions
    from cgd.types import Paths

    decisions.store(Paths(env, "BRA"), record(rid="D-DS-04", choice={"dispatch.solver": "highs"}, years=[2021]))
    waiver = record(
        rid="W-synthetic",
        kind="waiver",
        answers=["C-RE-01", "C-RE-02", "C-HY-02", "C-HY-03", "C-PL-05"],
        years=[2021],
        approved_by="test",
    )
    waiver.pop("choice")
    decisions.store(Paths(env, "BRA"), waiver)  # the synthetic fleet is not Brazil's
    complete_upstream(env, monkeypatch, 2021, brazil_like())
    results = {}
    for stage in ["renewables", "hydro", "assemble"]:
        code, out = runner.run_stage(env, "BRA", 2021, stage)
        assert out["status"] == "complete", out
        results[stage] = out
    ren = results["renewables"]["summary"]
    from cgd.references import References

    ember_2021 = References("BRA").capacity(2021)[0]
    assert ren["capacity_gw"]["Solar"] == pytest.approx(ember_2021["Solar"], abs=0.01)  # scaled to Ember 2021
    assert ren["capacity_gw"]["Wind"] == pytest.approx(ember_2021["Wind"], abs=0.01)
    assert set(results["renewables"]["checks"]) == {"C-RE-01", "C-RE-02"}
    hyd = results["hydro"]["summary"]
    assert hyd["scaled"] and len(hyd["monthly_factor"]) == 12
    assert set(results["hydro"]["checks"]) == {"C-HY-01", "C-HY-02", "C-HY-03"}
    assert results["hydro"]["checks"]["C-HY-01"] == "pass"
    asm = results["assemble"]["summary"]
    assert asm["peak_demand_gw"] == pytest.approx(8.5, abs=0.1)
    assert (Paths(env, "BRA", 2021).year_dir / "network_pypsa_earth.nc").exists()
    code, out = runner.run_stage(env, "BRA", 2021, "dispatch")
    assert out["status"] == "complete", out
    assert set(out["checks"]) == {"C-DS-01", "C-DS-02", "C-DS-03", "C-DS-04", "C-DS-05", "C-DS-06"}
    assert out["summary"]["stop"] in {"no_shedding", "shedding_not_caused_by_lines", "max_rounds"}
    status = json.loads((Paths(env, "BRA", 2021).year_dir / "dispatch/dispatch_status.json").read_text())
    assert status["stages"][0]["label"] == "original_limits"


def test_write_config(env, ember, monkeypatch):
    import yaml

    from cgd import pypsa_earth
    from cgd.profile import load_profile
    from cgd.references import References
    from cgd.types import Paths

    paths = write_profile(
        env,
        years=(2024, 2025),
        grid__nodes=200,
        grid__line_s_max_pu=0.8,
        plants__status_filter="Status != 'retired'",
        hydro__reservoir_hours=12.0,
        grid__isolated_grids="drop",
    )
    profile = load_profile(paths.profile)
    p = Paths(env, "BRA", 2025)
    cfg = yaml.safe_load(pypsa_earth.write_config(profile, p, References("BRA")).read_text())
    assert cfg["scenario"]["clusters"] == [200] and cfg["lines"]["s_max_pu"] == 0.8
    assert cfg["atlite"]["cutouts"]["BRA-2025-era5"]["x"] == [-75, -28]
    assert "Status != 'retired'" in cfg["electricity"]["powerplants_filter"]
    assert cfg["renewable"]["hydro"]["normalization"] == {"method": "irena", "year": 2023}
    assert cfg["renewable"]["hydro"]["hydro_max_hours_default"] == 12.0
    assert cfg["load_options"]["weather_year"] == 2024 and cfg["enable"]["download_osm_data"] is True
    assert cfg["clustering"]["simplify_network"]["p_threshold_drop_isolated"] > 0
    skeleton = yaml.safe_load(pypsa_earth.write_config(profile, p, References("BRA"), demand_only=True).read_text())
    assert skeleton["snapshots"]["start"] == "2024-01-01"


def test_population_and_coverage(tmp_path):
    import geopandas as gpd
    import rasterio
    from rasterio.transform import from_origin
    from shapely.geometry import box

    from cgd.network import population_by_region
    from cgd.weather import box_coverage

    data = np.ones((100, 100), dtype="float32")
    data[:, 50:] = 3.0  # the east half is three times as dense
    data[0, 0] = -99999
    tif = tmp_path / "pop.tif"
    with rasterio.open(
        tif,
        "w",
        driver="GTiff",
        height=100,
        width=100,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(0, 10, 0.1, 0.1),
        nodata=-99999,
    ) as dst:
        dst.write(data, 1)
    regions = gpd.GeoDataFrame({"name": ["west", "east"]}, geometry=[box(0, 0, 5, 10), box(5, 0, 10, 10)], crs=4326)
    people = population_by_region(regions, tif, max_px=20)  # decimated read keeps sums (to ~0.2%)
    assert people["east"] == pytest.approx(15000, rel=5e-3)
    assert people["west"] == pytest.approx(4999, rel=5e-3)
    assert box_coverage(regions, {"x": [-1, 11], "y": [-1, 11]}) == pytest.approx(1.0)
    assert box_coverage(regions, {"x": [0, 5], "y": [-1, 11]}) == pytest.approx(0.5, abs=0.01)


def test_connected_parts_and_capacity_groups():
    from cgd.grid import connected_parts
    from cgd.network import network_capacity_by_group

    n = brazil_like()
    n.add("Bus", "island", x=-30, y=-4, carrier="AC")
    n.add("Load", "island", bus="island", p_set=5.0)
    parts = connected_parts(n)
    assert len(parts) == 2 and parts[1] == {"buses": 1, "load_mw": 5.0, "gen_mw": 0.0}
    groups = network_capacity_by_group(n)
    assert groups["Hydro"] == pytest.approx(7.0) and groups["Gas"] == pytest.approx(5.0) and "Solar" not in groups


def test_assemble_options():
    from cgd import assemble

    n = brazil_like()
    rec = assemble.add_net_imports(n, 8.76, ["BR3"])
    assert rec["mw_per_bus"] == pytest.approx(1000.0) and n.generators.p_min_pu["BR3 net imports"] == 1.0
    assemble.add_net_imports(n, -8.76, ["BR1"])
    assert "BR1 net exports" in n.loads.index
    done = assemble.derate(n, {"coal": 0.1, "ror": 0.05})
    assert n.generators.p_max_pu["coal"] == pytest.approx(0.9) and done == {"coal": 0.1, "ror": 0.05}
    assert assemble.cap_pumped_storage(n, 0.1)["factor"] == pytest.approx(0.5)
    assert assemble.cap_pumped_storage(n, 5.0)["factor"] == 1.0  # never scales up
    assert assemble.structure_problems(n, "BR", 2021) == []
    assert "buses outside the country" in assemble.structure_problems(n, "AR", 2021)
    assert assemble.firm_capacity_gw(n) == pytest.approx((1500 * 0.9 + 5000 + 1500 + 1900 + 6000 + 100) / 1e3)


def test_renewable_capacity_factor_scaling():
    from cgd import renewables

    n = brazil_like()
    before = renewables.capacity_factors(n)
    rec = renewables.scale_availability(n, before, {"Solar": before["Solar"] * 1.2, "Wind": before["Wind"] * 0.5})
    after = renewables.capacity_factors(n)
    assert after["Wind"] == pytest.approx(before["Wind"] * 0.5)
    assert rec["Solar"]["factor"] == pytest.approx(1.2) and after["Solar"] < before["Solar"] * 1.2 + 1e-9


def test_demand_calibration(env, ember):
    from cgd import demand
    from cgd.profile import load_profile
    from cgd.references import References

    profile = load_profile(
        write_profile(env, "IND", "IN", "India", years=(2023,), demand__annual_level="scale_to_ember").profile
    )
    frame = pd.DataFrame(
        {"a": np.full(8760, 100_000.0), "b": np.full(8760, 50_000.0)},
        index=pd.date_range("2023-01-01", periods=8760, freq="h"),
    )
    scaled, factor, target = demand.calibrate(frame, profile, 2023, References("IND"), beyond=False)
    assert scaled.to_numpy().sum() / 1e6 == pytest.approx(target) and (scaled.a / scaled.b == 2).all()


def test_imputed_commissioning_dates_are_flagged():
    """powerplantmatching's filled-in mean (a fractional year shared by a fuel's undated plants) is flagged."""
    from cgd import plants

    frame = pd.DataFrame(
        {
            "Fueltype": ["Solar"] * 6 + ["Solar", "Hard Coal", "Hard Coal", "Wind"],
            "DateIn": [2017.355797] * 6 + [2017.0, 2003.5, 2003.5, 2012.886076],
            "Capacity": [100.0] * 10,
        }
    )
    flag = plants.imputed_dates(frame, min_plants=5)
    assert flag.tolist() == [True] * 6 + [False] * 4  # coal 2003.5 x2 and a single wind value are not
    frame["DateIn_imputed"] = flag
    gw, total, values = plants.imputed_by_group(frame)
    assert (
        gw == {"Solar": 0.6} and total == {"Solar": 0.7, "Coal": 0.2, "Wind": 0.1} and values == {"Solar": [2017.356]}
    )
    assert not plants.imputed_dates(frame.drop(columns="DateIn")).any()


def test_imputed_dates_check():
    from cgd.checks import THRESHOLDS
    from cgd.checks.plants import check_imputed_dates

    assert check_imputed_dates({"Solar": 50.1}, {"Solar": 89.7, "Coal": 237.0}, THRESHOLDS["C-PL-06"]).status == "warn"
    assert check_imputed_dates({"Coal": 2.2}, {"Coal": 237.0}, THRESHOLDS["C-PL-06"]).status == "pass"


def test_inflow_placed_within_turbine_capacity():
    """A unit given more water than its turbines can pass keeps 90% of their capacity; the rest moves to the
    unit with room, on that unit's own hourly shape; every month's total is unchanged (D-HY-04)."""
    from cgd import hydro

    idx = pd.date_range("2021-01-01", "2022-01-01", freq="h", inclusive="left")
    rng = np.random.default_rng(0)
    inflow = pd.DataFrame(
        {
            "small": rng.uniform(900, 1100, len(idx)),  # ~1000 MW into a 100 MW unit
            "big": rng.uniform(100, 300, len(idx)),
        },
        index=idx,
    )  # ~200 MW into a 2000 MW unit
    p_nom = pd.Series({"small": 100.0, "big": 2000.0})
    eff = pd.Series({"small": 0.9, "big": 0.9})
    out, rec = hydro.place_inflow(inflow, p_nom, eff, {1: 5000.0})
    month = idx.month
    assert np.allclose(out.groupby(month).sum().sum(axis=1).drop(1), inflow.groupby(month).sum().sum(axis=1).drop(1))
    assert out.groupby(month).sum().sum(axis=1)[1] == pytest.approx(inflow[month == 1].to_numpy().sum() + 5000.0)
    hours = pd.Series(month).value_counts().sort_index().to_numpy()
    assert np.allclose(out.small.groupby(month).sum().to_numpy(), 100.0 * hours / 0.9 * 0.9)
    ratio = out.big / inflow.big  # the receiver keeps its own shape
    assert ratio[month == 3].std() < 1e-9 and ratio[month == 3].mean() > 1
    assert rec["unplaced_twh"] == 0 and rec["units_capped"] == 1 and rec["added_twh"] == pytest.approx(0.005)


def test_weather_box_across_zero_degrees():
    """A box across 0 degrees longitude (Western Europe, -6..18) reads two runs of NCAR's 0..360 grid; a box on one
    side reads one run, in its own frame."""
    from cgd import ncar_era5

    lon_all = np.arange(0, 360, 0.25)
    slices, lon = ncar_era5.column_runs(lon_all, [-6.0, 18.0])
    assert [(s.start, s.stop) for s in slices] == [(1415, 1440), (0, 74)]
    assert lon[0] == pytest.approx(-6.25) and lon[-1] == pytest.approx(18.25) and np.all(np.diff(lon) == 0.25)
    slices, lon = ncar_era5.column_runs(lon_all, [-75.0, -28.0])  # Brazil: one run, negative frame
    assert len(slices) == 1 and lon[0] == pytest.approx(-75.25)
    slices, lon = ncar_era5.column_runs(lon_all, [67.0, 99.0])  # India: one run, 0..360 frame
    assert len(slices) == 1 and lon[0] == pytest.approx(66.75)
    field = np.arange(1440)[None, :] * np.ones((3, 1))
    assert ncar_era5.read_columns(field, (slice(0, 3),), ncar_era5.column_runs(lon_all, [-6.0, 18.0])[0]).shape == (
        3,
        99,
    )


def test_bioenergy_capped_to_reference():
    """Biomass availability so available energy equals the reference (D-PL-09); never above 100%."""
    import pypsa

    from cgd import assemble

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2021-01-01", periods=8760, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", "bio", bus="b", carrier="biomass", p_nom=1000.0)
    rec = assemble.cap_bioenergy(n, 3.504)  # 3.504 TWh on 1 GW = 40%
    assert n.generators.p_max_pu["bio"] == pytest.approx(0.4) and rec["short_twh"] == 0
    rec = assemble.cap_bioenergy(n, 20.0)  # more than 1 GW can make: capped at 100%
    assert n.generators.p_max_pu["bio"] == 1.0 and rec["short_twh"] == pytest.approx(20.0 - 8.76)


def test_net_trade_spread_by_demand():
    """Net exports as flat loads, split over buses by demand (D-GR-07 ember_net_trade_by_demand)."""
    from cgd import assemble

    n = brazil_like()
    rec = assemble.add_net_trade_by_demand(n, -8.76)  # 1,000 MW of exports
    exports = n.loads[n.loads.carrier == "exports"]
    assert rec["flat_mw"] == pytest.approx(1000.0) and exports.p_set.sum() == pytest.approx(1000.0)
    assert exports.p_set["BR1 net exports"] == pytest.approx(350.0)  # BR1 holds 35% of demand
    assert not n.loads_t.p_set.columns.str.contains("net exports").any()  # static, not time series
    n2 = brazil_like()
    assemble.add_net_trade_by_demand(n2, 8.76)
    assert n2.generators.p_nom[n2.generators.carrier == "imports"].sum() == pytest.approx(1000.0)


def market_prices():
    months = pd.period_range("2021-01", "2021-12", freq="M")
    return pd.DataFrame(
        {
            "gas_eur_per_mwh_th": np.linspace(20, 90, 12),
            "coal_eur_per_mwh_th": 10.0,
            "oil_eur_per_mwh_th": 40.0,
            "eua_eur_per_t": 50.0,
        },
        index=months,
    )


def test_market_costs():
    """Monthly fuel and EU ETS prices give hourly costs: VOM + (fuel + EUA x CO2) / efficiency (D-DS-05)."""
    import pypsa

    from cgd import costs

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2021-01-01", periods=8760, freq="h"))
    n.add("Bus", "b")
    for c, co2 in [("coal", 0.3361), ("lignite", 0.4069), ("CCGT", 0.198)]:
        n.add("Carrier", c, co2_emissions=co2)
    table = pd.Series(
        {
            ("coal", "fuel"): 9.5542,
            ("coal", "VOM"): 3.2612,
            ("lignite", "fuel"): 3.2985,
            ("lignite", "VOM"): 3.2612,
            ("gas", "fuel"): 24.568,
            ("CCGT", "VOM"): 4.6562,
        }
    )
    n.add(
        "Generator", "coal", bus="b", carrier="coal", p_nom=100, efficiency=0.356, marginal_cost=3.2612 + 9.5542 / 0.356
    )
    n.add(
        "Generator", "lig", bus="b", carrier="lignite", p_nom=100, efficiency=0.33, marginal_cost=3.2612 + 3.2985 / 0.33
    )
    n.add("Generator", "gas", bus="b", carrier="CCGT", p_nom=100, efficiency=0.56, marginal_cost=4.6562 + 24.568 / 0.56)
    rec = costs.set_market_costs(n, market_prices(), table, carbon=True)
    mc = n.generators_t.marginal_cost
    assert mc.loc["2021-01-15 12:00", "coal"] == pytest.approx(3.2612 + (10 + 50 * 0.3361) / 0.356)
    assert mc.loc["2021-01-15 12:00", "lig"] == pytest.approx(3.2612 + (3.2985 + 50 * 0.4069) / 0.33)  # not traded
    assert mc.loc["2021-12-15 12:00", "gas"] == pytest.approx(4.6562 + (90 + 50 * 0.198) / 0.56)
    assert rec["by_carrier"]["coal"]["before_eur_per_mwh"] == pytest.approx(30.1, abs=0.01)
    assert mc.loc["2021-01-15 12:00", "gas"] < mc.loc["2021-01-15 12:00", "coal"]  # cheap gas: gas first
    assert mc.loc["2021-12-15 12:00", "gas"] > mc.loc["2021-12-15 12:00", "coal"]  # dear gas: coal first
    n.generators_t.marginal_cost = n.generators_t.marginal_cost.iloc[:, :0]
    n.generators.loc["coal", "marginal_cost"] = 3.2612 + 9.5542 / 0.356
    with pytest.raises(ValueError, match="not the VOM"):
        costs.set_market_costs(
            n,
            market_prices(),
            table.drop(("coal", "fuel")).combine_first(pd.Series({("coal", "fuel"): 1.0})),
            carbon=False,
        )


def test_price_sources_parse(tmp_path):
    """Pink Sheet, ECB and EEX layouts as published; conversions to EUR per MWh of fuel."""
    import zipfile

    from cgd import costs

    pink = pd.DataFrame(
        [[None] * 4] * 4
        + [
            ["", "Natural gas, Europe", "Coal, South African **", "Crude oil, Brent"],
            ["", "($/mmbtu)", "($/mt)", "($/bbl)"],
            ["2021M01", 10.0, 100.0, 50.0],
            ["2021M02", 20.0, 110.0, 60.0],
        ]
    )
    with pd.ExcelWriter(tmp_path / "pink.xlsx") as w:
        pink.to_excel(w, sheet_name="Monthly Prices", header=False, index=False)
    pd.DataFrame({"TIME_PERIOD": ["2021-01", "2021-02"], "OBS_VALUE": [1.2, 1.25]}).to_csv(
        tmp_path / "ecb.csv", index=False
    )
    report = pd.DataFrame(
        [
            [None] * 5,
            [None, "Date", "Auction Price €/tCO2", "Contract", "Status"],
            [None, "2021-01-05", 30.0, "T4PA", "successful"],
            [None, "2021-01-06", 34.0, "T4PA", "successful"],
            [None, "2021-01-07", 99.0, "EAA4", "successful"],
            [None, "2021-02-02", 40.0, "T4PA", "cancelled"],
            [None, "2021-02-03", 38.0, "T4PA", "successful"],
        ]
    )
    buf = tmp_path / "emission-spot-primary-market-auction-report-2021-data.xlsx"
    with pd.ExcelWriter(buf) as w:
        report.to_excel(w, sheet_name="Primary Market Auction", header=False, index=False)
    with zipfile.ZipFile(tmp_path / "eex.zip", "w") as z:
        z.write(buf, "archive/" + buf.name)
    t = costs.monthly_prices(tmp_path / "pink.xlsx", tmp_path / "ecb.csv", tmp_path / "eex.zip", "2021-01", "2021-02")
    assert t.loc["2021-01", "gas_eur_per_mwh_th"] == pytest.approx(10 / 0.293071 / 1.2)
    assert t.loc["2021-01", "coal_eur_per_mwh_th"] == pytest.approx(100 / 6.978 / 1.2)
    assert t.loc["2021-02", "oil_eur_per_mwh_th"] == pytest.approx(60 / 1.7 / 1.25)
    assert t.loc["2021-01", "eua_eur_per_t"] == pytest.approx(32.0)  # aviation auction left out
    assert t.loc["2021-02", "eua_eur_per_t"] == pytest.approx(38.0)  # cancelled auction left out
