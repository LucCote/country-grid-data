"""Phase 2: the ported functions behave exactly like country_networks/country_network.py with
default settings (plant cleanup, converter merge, demand tail and relabel, renewable and hydro
scaling, line raising). Synthetic inputs, so these run anywhere; test_simplified.py's
cluster-data versions are in test_cluster_regression.py."""

import argparse
import json
import shutil

import numpy as np
import pandas as pd
import pytest

from conftest import FIXTURES, write_profile


def reference_folder(out):
    """The original code reads Ember from <out>/reference/."""
    (out / "reference").mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / "ember_yearly_sample.csv", out / "reference/ember_yearly_global.csv")
    shutil.copy(FIXTURES / "ember_monthly_sample.csv", out / "reference/ember_monthly_global.csv")


def plant_list():
    gem = "{'GEM': ['G1']}"
    geo = "{'GEO': ['X1']}"
    rows = [
        ("Ramagundam STPS", "Hard Coal", "Steam Turbine", 2600.0, 18.76, 79.46, gem),
        ("Vindhyachal Stps Coal India", "Oil", "Steam Turbine", 4760.0, 18.761, 79.461, geo),  # GEO coal as oil, 0.1 km
        ("Mundra Gas", "CCGT", "CCGT", 1000.0, 22.8, 69.7, gem),
        ("Old Gas Plant", "CCGT", "CCGT", 500.0, 22.801, 69.701, "{'GPD': ['P1'], 'CARMA': ['C1']}"),  # duplicate
        ("Remote Diesel", "Oil", "Combustion Engine", 300.0, 30.0, 75.0, geo),  # GEO-only, kept
        ("Tarapur Atomic", "Oil", "Steam Turbine", 1400.0, 19.83, 72.66, geo),  # name says nuclear
        ("Sugar Mill Cogen", "Solid Biomass", "Steam Turbine", 60.0, 17.0, 74.0, gem),
        ("Bhira Pumped", "Hydro", "Pumped Storage", 150.0, 18.4, 73.4, gem),
        ("Bhakra Dam", "Hydro", "Reservoir", 1325.0, 31.4, 76.4, gem),
        ("Unnamed Biogas", "Biogas", "", 5.0, 12.0, 77.0, None),
    ]
    frame = pd.DataFrame(rows, columns=["Name", "Fueltype", "Technology", "Capacity", "lat", "lon", "projectID"])
    frame["Country"] = "India"
    return frame


def test_plant_cleanup_matches_original(env, ember, original, tmp_path):
    from cgd import plants
    from cgd.profile import load_profile
    from cgd.references import References

    reference_folder(tmp_path)
    csv = tmp_path / "old" / "powerplants.csv"
    csv.parent.mkdir()
    plant_list().to_csv(csv)
    old_record = original.clean_powerplants(csv, "IND", 2020, tmp_path, tmp_path / "old" / "record.json")
    profile = load_profile(write_profile(env, "IND", "IN", "India").profile)
    frame = pd.read_csv(csv.with_name("powerplants_raw.csv"), index_col=0)
    reference, _ = plants.reference_capacity(profile, References("IND"), 2020)
    new_record = plants.clean(frame, profile, reference)
    new_csv = tmp_path / "new.csv"
    frame.to_csv(new_csv)
    # the one intended difference: the DateIn_imputed flag (D-PL-08), which the original did not write
    pd.testing.assert_frame_equal(
        pd.read_csv(csv, index_col=0), pd.read_csv(new_csv, index_col=0).drop(columns="DateIn_imputed")
    )
    for key in ["relabelled", "duplicates_dropped", "duplicates_dropped_gw", "ember_scaling"]:
        assert old_record[key] == new_record[key], key
    assert {r["name"] for r in new_record["relabelled"]} == {"Vindhyachal Stps Coal India", "Tarapur Atomic"}
    assert {d["name"] for d in new_record["duplicates_dropped"]} == {"Vindhyachal Stps Coal India", "Old Gas Plant"}


def test_plant_rerun_leaves_file_untouched(env, ember, tmp_path):
    from cgd import plants
    from cgd.profile import load_profile
    from cgd.references import References
    from cgd.util import digest, keep_raw, replace_if_changed

    profile = load_profile(write_profile(env, "IND", "IN", "India").profile)
    csv, record = tmp_path / "powerplants.csv", tmp_path / "record.json"
    plant_list().to_csv(csv)
    for _ in range(2):
        raw = keep_raw(csv, record, "powerplants_raw.csv")
        frame = pd.read_csv(raw, index_col=0)
        plants.clean(frame, profile, plants.reference_capacity(profile, References("IND"), 2020)[0])
        frame.to_csv(tmp_path / "tmp.csv")
        changed = replace_if_changed(tmp_path / "tmp.csv", csv)
        record.write_text(json.dumps({"output_sha256": digest(csv)}))
    assert changed is False  # second run: same bytes, file kept


def small_network(year=2021, hours=None):
    import pypsa

    n = pypsa.Network()
    snapshots = pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", inclusive="left", freq="h")
    n.set_snapshots(snapshots[:hours] if hours else snapshots)
    return n


def converter_workspace(root, name="china-2020"):
    """A simplified network with two converter buses (load on one) and its regions and busmap."""
    import geopandas as gpd
    from shapely.geometry import box

    n = small_network(hours=24)
    for bus, x, y, carrier in [
        ("a", 100, 30, "AC"),
        ("b", 101, 30, "AC"),
        ("c", 110, 35, "AC"),
        ("d1", 100.01, 30, "DC"),
        ("d2", 110.01, 35, "DC"),
        ("d3", 105, 32, "DC"),
    ]:
        n.add("Bus", bus, x=x, y=y, carrier=carrier, v_nom=500)
    n.add("Line", "ab", bus0="a", bus1="b", s_nom=1000, x=0.1, length=100)
    n.add("Line", "bc", bus0="b", bus1="c", s_nom=1000, x=0.1, length=600)
    n.add("Link", "conv1", bus0="a", bus1="d1", p_nom=3000, carrier="B2B")
    n.add("Link", "conv2", bus0="d2", bus1="c", p_nom=3000, carrier="B2B")
    n.add("Link", "hvdc", bus0="d1", bus1="d2", p_nom=3000, carrier="DC", length=1200)
    for bus, mw in [("a", 500), ("c", 800), ("d1", 50), ("d3", 5)]:
        n.add("Load", f"load {bus}", bus=bus, p_set=pd.Series(mw + np.arange(24), index=n.snapshots))
    n.add("Generator", "g c", bus="c", p_nom=2000, carrier="coal")
    n.add("Generator", "g d2", bus="d2", p_nom=10, carrier="solar")
    (root / "networks" / name).mkdir(parents=True)
    n.export_to_netcdf(root / "networks" / name / "elec_s.nc")
    regions = root / "resources" / name / "bus_regions"
    regions.mkdir(parents=True)
    shapes = gpd.GeoDataFrame(
        {"name": ["a", "b", "c", "d1", "d2", "d3"]}, geometry=[box(i, 0, i + 1, 1) for i in range(6)], crs=4326
    )
    shapes.to_file(regions / "regions_onshore_elec_s.geojson", driver="GeoJSON")
    pd.DataFrame({"busmap": ["a", "b", "c", "d1", "d2", "d3"]}, index=["a", "b", "c", "d1", "d2", "d3"]).to_csv(
        regions / "busmap_elec_s.csv"
    )
    return name


def test_converter_merge_matches_original(original, tmp_path):
    import geopandas as gpd
    import pypsa

    from cgd.grid import merge_converter_buses

    for tag in ["old", "new"]:
        converter_workspace(tmp_path / tag)
    r_old = original.merge_converter_buses(tmp_path / "old", "china-2020")
    r_new = merge_converter_buses(tmp_path / "new", "china-2020")
    assert r_old == r_new and r_new["dc_buses_merged"] == 3
    a, b = (pypsa.Network(tmp_path / t / "networks/china-2020/elec_s.nc") for t in ["old", "new"])
    assert list(a.buses.index) == list(b.buses.index) == ["a", "b", "c"]
    for comp in ["generators", "lines", "links", "loads"]:
        assert getattr(a, comp).index.equals(getattr(b, comp).index), comp
    assert list(b.links.index) == ["hvdc"] and (b.links.bus0["hvdc"], b.links.bus1["hvdc"]) == ("a", "c")
    pd.testing.assert_frame_equal(a.loads_t.p_set, b.loads_t.p_set)
    regions = [
        gpd.read_file(tmp_path / t / "resources/china-2020/bus_regions/regions_onshore_elec_s.geojson")
        for t in ["old", "new"]
    ]
    assert sorted(regions[0].name) == sorted(regions[1].name) == ["a", "b", "c"]
    busmaps = [pd.read_csv(tmp_path / t / "resources/china-2020/bus_regions/busmap_elec_s.csv") for t in ["old", "new"]]
    assert busmaps[0].equals(busmaps[1])
    assert merge_converter_buses(tmp_path / "new", "china-2020") is None  # idempotent


def national_parquet(path, iso3="IND", missing=5):
    hours = pd.date_range("2021-01-01", "2025-01-01", inclusive="left", freq="h")[:-missing]
    load = 150_000 + 30_000 * np.sin(np.arange(len(hours)) * 2 * np.pi / 24)
    pd.DataFrame({"Entity code": iso3, "Time (UTC)": hours.tz_localize("UTC"), "Forecast load (MW)": load}).to_parquet(
        path
    )
    return hours, load


def test_demand_tail_and_relabel_match_original(original, tmp_path):
    from cgd import demand

    hours, load = national_parquet(tmp_path / "dc.parquet")
    in_2024 = hours[hours.year == 2024]
    shares = np.array([0.5, 0.3, 0.2])
    frame = pd.DataFrame(load[-len(in_2024) :, None] * shares[None, :], index=in_2024, columns=["n1", "n2", "n3"])
    frame.index.name = "time"
    frame.to_csv(tmp_path / "profiles.csv")
    original.fill_demandcast_tail(tmp_path / "profiles.csv", "IND", tmp_path / "dc.parquet", tmp_path / "rec.json")
    old = pd.read_csv(tmp_path / "profiles.csv", index_col=0, parse_dates=True)
    new, record = demand.fill_tail(frame, 2024, demand.demandcast_national(tmp_path / "dc.parquet", "IND"), 12)
    pd.testing.assert_frame_equal(old, new, check_freq=False)
    assert len(record["filled_utc_hours"]) == 5
    with pytest.raises(ValueError, match="D-DM-03"):
        demand.fill_tail(frame, 2024, demand.demandcast_national(tmp_path / "dc.parquet", "IND"), 4)
    original.relabel_2024_as(tmp_path / "profiles.csv", 2025)
    old25 = pd.read_csv(tmp_path / "profiles.csv", index_col=0, parse_dates=True)
    pd.testing.assert_frame_equal(old25, demand.relabel_year(new, 2025), check_freq=False)
    leap = demand.relabel_year(demand.relabel_year(new, 2025), 2028)  # into a leap year
    assert len(leap) == 8784 and leap.index[0].year == 2028


def renewable_network(path, year=2021):
    n = small_network(year)
    n.add("Bus", "b", x=-47, y=-15, carrier="AC")
    rng = np.random.default_rng(1)
    for name, carrier, p_nom in [
        ("s1", "solar", 2000.0),
        ("w1", "onwind", 5000.0),
        ("w2", "onwind", 4000.0),
        ("r1", "ror", 3000.0),
    ]:
        n.add(
            "Generator",
            name,
            bus="b",
            carrier=carrier,
            p_nom=p_nom,
            p_nom_max=p_nom,
            p_max_pu=pd.Series(rng.uniform(0.05, 0.6, len(n.snapshots)), index=n.snapshots),
        )
    n.add(
        "StorageUnit",
        "h1",
        bus="b",
        carrier="hydro",
        p_nom=50000,
        max_hours=6,
        inflow=pd.Series(rng.uniform(1e4, 4e4, len(n.snapshots)), index=n.snapshots),
    )
    n.add("StorageUnit", "p1", bus="b", carrier="PHS", p_nom=1000, max_hours=6)
    n.export_to_netcdf(path)


def test_renewable_and_hydro_scaling_match_original(env, ember, original, tmp_path):
    import pypsa

    from cgd import hydro, renewables
    from cgd.references import References

    reference_folder(tmp_path)
    renewable_network(tmp_path / "old.nc")
    shutil.copy(tmp_path / "old.nc", tmp_path / "new.nc")
    original.scale_renewables_to_ember(tmp_path / "old.nc", "BRA", 2021, tmp_path)
    original.scale_hydro_to_ember(tmp_path / "old.nc", "BRA", 2021, tmp_path)
    refs = References("BRA")
    n = pypsa.Network(tmp_path / "new.nc")
    ember_cap, _ = refs.capacity(2021)
    renewables.scale_capacity(n, {k: ember_cap[k] for k in ("Solar", "Wind")})
    record = hydro.scale_monthly(n, refs.hydro_monthly_twh(2021))
    old = pypsa.Network(tmp_path / "old.nc")
    pd.testing.assert_series_equal(old.generators.p_nom, n.generators.p_nom)
    pd.testing.assert_frame_equal(old.storage_units_t.inflow, n.storage_units_t.inflow)
    pd.testing.assert_frame_equal(old.generators_t.p_max_pu, n.generators_t.p_max_pu)
    month = n.snapshots.month
    model = hydro.monthly_twh(n)
    target = refs.hydro_monthly_twh(2021)
    clipped_months = record["run_of_river_clipped_twh"] > 0
    assert clipped_months or np.allclose(model.to_numpy(), target.to_numpy(), rtol=1e-6)
    assert len(set(month)) == 12


def dispatch_network():
    """Three buses; cheap generation at a, load at c behind a weak line: the grid forces shedding."""
    n = small_network(hours=6)
    for bus, x in [("a", 0.0), ("b", 1.0), ("c", 2.0)]:
        n.add("Bus", bus, x=x, y=0.0, carrier="AC", v_nom=380)
    n.add("Line", "ab", bus0="a", bus1="b", s_nom=500, x=0.1, r=0.01, length=110, s_max_pu=0.7)
    n.add("Line", "bc", bus0="b", bus1="c", s_nom=100, x=0.1, r=0.01, length=110, s_max_pu=0.7)
    n.add("Generator", "g a", bus="a", p_nom=1000, marginal_cost=20, carrier="coal")
    n.add("Generator", "g b", bus="b", p_nom=50, marginal_cost=60, carrier="CCGT")
    n.add("Load", "load c", bus="c", p_set=pd.Series([200, 250, 300, 280, 220, 210.0], index=n.snapshots))
    n.add("Load", "load b", bus="b", p_set=50.0)
    return n


def test_line_raising_matches_original(original, tmp_path):
    from cgd import dispatch

    pytest.importorskip("highspy")

    def runner(module, n, summary):
        def solve(network, label):
            module.optimize(network, "highs", None, 1)
            summary["stages"].append(module.shed_summary(network, label, 0))

        return solve

    old_n, new_n = dispatch_network(), dispatch_network()
    original.add_shedding(old_n, 10_000)
    dispatch.add_shedding(new_n, 10_000)
    args = argparse.Namespace(raise_price_share=0.1, voll=10_000, raise_step=0.25, max_rounds=15, time_budget_hours=1)
    old_summary, new_summary = {"stages": []}, {"stages": []}
    _, old_table = original.raise_lines(old_n, runner(original, old_n, old_summary), args, old_summary)
    opts = dispatch.RaiseOptions(10_000, 0.1, 0.25, 15, 1)
    checkpoint = dispatch.Checkpoint(tmp_path, {"test": 1})
    _, _, new_table = dispatch.raise_lines(new_n, runner(dispatch, new_n, new_summary), opts, new_summary, checkpoint)
    assert old_summary["line_raising"]["stop"] == new_summary["line_raising"]["stop"] == "no_shedding"
    assert old_summary["line_raising"]["rounds"] == new_summary["line_raising"]["rounds"]
    pd.testing.assert_frame_equal(old_table.reset_index(drop=True), new_table.reset_index(drop=True))
    assert new_summary["stages"][0]["shed_mwh"] > 0 and new_summary["stages"][-1]["shed_mwh"] <= 1.0


def test_line_raising_resumes_from_checkpoint(tmp_path):
    from cgd import dispatch

    pytest.importorskip("highspy")
    full, summary = dispatch_network(), {"stages": []}
    dispatch.add_shedding(full, 10_000)

    def solve(network, label):
        dispatch.optimize(network, "highs", None, 1)
        summary["stages"].append(dispatch.shed_summary(network, label, 0))

    opts = dispatch.RaiseOptions(10_000, 0.1, 0.25, 1, 1)  # stop after one round
    checkpoint = dispatch.Checkpoint(tmp_path, {"test": 2})
    dispatch.raise_lines(full, solve, opts, summary, checkpoint)
    assert checkpoint.state_file.exists()
    resumed, summary2 = dispatch_network(), {"stages": []}
    dispatch.add_shedding(resumed, 10_000)

    def solve2(network, label):
        dispatch.optimize(network, "highs", None, 1)
        summary2["stages"].append(dispatch.shed_summary(network, label, 0))

    opts.max_rounds = 15
    _, solved, table = dispatch.raise_lines(resumed, solve2, opts, summary2, checkpoint)
    assert summary2["stages"][0]["label"] == "round_1"  # started from the checkpoint
    assert summary2["line_raising"]["stop"] == "no_shedding" and len(table)
    assert set(table.name) >= {"bc"}
