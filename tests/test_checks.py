"""Checks: the catalogue is complete, each check passes and fails where it should, and the
problems found in India/China/Brazil (Phase 3 fixtures, as their numbers) fail their checks."""

import re

from cgd.checks import ADDRESSED_BY, THRESHOLDS
from cgd.checks import (
    demand as dm,
)
from cgd.checks import (
    dispatch as ds,
)
from cgd.checks import (
    grid as gr,
)
from cgd.checks import (
    hydro as hy,
)
from cgd.checks import (
    plants as pl,
)
from cgd.checks import (
    renewables as re_,
)
from cgd.checks import (
    weather as wx,
)
from conftest import TOOLKIT

T = THRESHOLDS


def test_catalogue_matches_checks_md():
    ids = set(re.findall(r"^\| (C-[A-Z]{2}-\d{2}) ", (TOOLKIT / "docs" / "checks.md").read_text(), re.M))
    assert ids == set(THRESHOLDS) == set(ADDRESSED_BY)


def test_weather():
    assert wx.check_cutout_complete(0, [], 0, T["C-WX-01"]).status == "pass"
    assert wx.check_cutout_complete(24, ["ro"], 0, T["C-WX-01"]).status == "fail"
    assert wx.check_box_coverage(1.0, T["C-WX-02"]).status == "pass"
    assert wx.check_box_coverage(0.99, T["C-WX-02"]).status == "warn"
    assert wx.check_box_coverage(0.9, T["C-WX-02"]).status == "fail"


def test_grid():
    one = [{"buses": 100, "load_mw": 5e4, "gen_mw": 8e4}]
    assert gr.check_connected_parts(one, T["C-GR-01"]).status == "pass"
    island = one + [{"buses": 3, "load_mw": 50, "gen_mw": 80}]
    assert gr.check_connected_parts(island, T["C-GR-01"]).status == "warn"
    assert gr.check_dc_buses(0, T["C-GR-02"]).status == "pass"
    assert gr.check_backbone_nodes(48, 50, T["C-GR-03"]).status == "pass"
    assert gr.check_backbone_nodes(40, 50, T["C-GR-03"]).status == "warn"
    assert gr.check_grid_vs_anchor(1000.0, 1000.0, T["C-GR-04"]).status == "pass"
    assert gr.check_grid_vs_anchor(1010.0, 1000.0, T["C-GR-04"]).status == "warn"


def test_fixture_china_before_converter_merge():
    """China 2020: 171 converter buses with load and no generation; 200 clusters -> ~29 AC nodes."""
    parts = [{"buses": 29, "load_mw": 7e5, "gen_mw": 2e6}] + [{"buses": 1, "load_mw": 900, "gen_mw": 0}] * 171
    assert gr.check_connected_parts(parts, T["C-GR-01"]).status == "fail"
    assert gr.check_dc_buses(171, T["C-GR-02"]).status == "warn"
    assert gr.check_backbone_nodes(29, 200, T["C-GR-03"]).status == "fail"


def test_demand():
    assert dm.check_annual_demand(510, 500, None, T["C-DM-01"]).status == "pass"
    assert dm.check_annual_demand(540, 500, None, T["C-DM-01"]).status == "warn"
    assert dm.check_annual_demand(510, 500, 600, T["C-DM-01"]).status == "fail"  # national disagrees
    assert dm.check_peak(299, 250, T["C-DM-02"]).status == "warn"  # India 2024: +20%
    assert dm.check_peak(299, None, T["C-DM-02"]).status == "warn"  # no reference registered
    assert dm.check_positive_hours(0, T["C-DM-04"]).status == "pass"
    assert dm.check_positive_hours(8, T["C-DM-04"]).status == "fail"  # DemandCast 2024 tail
    even = {f"n{i}": 0.1 for i in range(10)}
    assert dm.check_node_population(even, even, T["C-DM-03"]).status == "pass"


def test_fixture_china_demand_at_gadm_level_1():
    """Level-1 split: a remote western-Sichuan node gets 1.2% of load with 0.1% of the people."""
    load = {"remote": 0.012, "city": 0.5, "rest": 0.488}
    people = {"remote": 0.001, "city": 0.45, "rest": 0.549}
    result = dm.check_node_population(load, people, T["C-DM-03"])
    assert result.status == "fail" and "remote" in result.message


def test_plants():
    ember = {"Coal": 226.0, "Gas": 25.0, "Other fossil": 17.1, "Hydro": 46.0}
    assert pl.check_capacity_by_fuel(dict(ember), ember, T["C-PL-01"]).status == "pass"
    assert pl.check_old_only({"Coal": 5.0}, {"Coal": 200.0}, T["C-PL-02"]).status == "pass"
    assert pl.check_capacity_lost({"Coal": 200.0}, {"Coal": 200.0}, T["C-PL-03"]).status == "pass"
    assert pl.check_capacity_lost({"Coal": 200.0}, {"Coal": 198.5}, T["C-PL-03"]).status == "warn"
    assert pl.check_pumped_storage(31.0, 31.0, T["C-PL-04"]).status == "pass"
    assert pl.check_firm_margin(130, 100, T["C-PL-05"]).status == "pass"
    assert pl.check_firm_margin(97, 100, T["C-PL-05"]).status == "warn"
    assert pl.check_firm_margin(85, 100, T["C-PL-05"]).status == "fail"


def test_fixture_india_2020_raw_plant_list():
    """India 2020 before cleanup: 'oil' 61 GW vs Ember other fossil 17.1 GW; the large records only in GEO."""
    model = {"Coal": 205.0, "Gas": 25.0, "Other fossil": 61.0, "Hydro": 46.0}
    ember = {"Coal": 226.0, "Gas": 25.0, "Other fossil": 17.1, "Hydro": 46.0}
    assert pl.check_capacity_by_fuel(model, ember, T["C-PL-01"]).status == "fail"
    assert (
        pl.check_old_only(
            {"Other fossil": 52.0, "Coal": 30.0}, {"Other fossil": 61.0, "Coal": 205.0}, T["C-PL-02"]
        ).status
        == "fail"
    )
    assert pl.check_firm_margin(1.55 * 200, 200, T["C-PL-05"]).status == "pass"
    assert pl.check_firm_margin(1.65 * 200, 200, T["C-PL-05"]).status == "warn"


def test_fixture_network_without_bio_relabel():
    """All bioenergy dropped (Brazil: 16 GW)."""
    result = pl.check_capacity_lost({"Bioenergy": 16.0, "Hydro": 103.0}, {"Hydro": 103.0}, T["C-PL-03"])
    assert result.status == "fail" and "Bioenergy" in result.message


def test_fixture_china_pumped_storage():
    assert pl.check_pumped_storage(81.0, 31.0, T["C-PL-04"]).status == "fail"


def test_renewables():
    assert (
        re_.check_re_capacity({"Solar": 20.0, "Wind": 21.0}, {"Solar": 20.5, "Wind": 21.2}, T["C-RE-01"]).status
        == "pass"
    )
    assert re_.check_re_capacity({"Solar": 20.0}, {"Solar": 30.0}, T["C-RE-01"]).status == "fail"
    assert re_.check_capacity_factor({"Solar": 0.2}, {"Solar": 0.21}, T["C-RE-02"]).status == "pass"


def test_fixture_brazil_wind_capacity_factor():
    result = re_.check_capacity_factor({"Wind": 0.21}, {"Wind": 0.40}, T["C-RE-02"])
    assert result.status == "warn" and "Wind" in result.message  # -47.5%: warn (fail at 50%)


def test_hydro():
    assert hy.check_hydro_monthly_positive([30.0] * 12, T["C-HY-01"]).status == "pass"
    assert hy.check_hydro_annual(400, 420, T["C-HY-02"]).status == "pass"
    assert hy.check_ror_clipped(0.1, 100, T["C-HY-03"]).status == "pass"
    assert hy.check_ror_clipped(1.65, 60, T["C-HY-03"]).status == "warn"  # Brazil 2023


def test_fixture_brazil_2024_with_irena_2024_hydro():
    assert hy.check_hydro_monthly_positive([0.0] * 12, T["C-HY-01"]).status == "fail"
    assert hy.check_hydro_annual(0.0, 420, T["C-HY-02"]).status == "fail"


def test_dispatch():
    ember = {"Coal": 100.0, "Gas": 50.0, "Hydro": 350.0, "Solar": 5.0}
    assert (
        ds.check_generation_mix({"Coal": 105.0, "Gas": 45.0, "Hydro": 345.0, "Solar": 9.0}, ember, T["C-DS-01"]).status
        == "pass"
    )  # solar < 5%: not judged
    assert ds.check_generation_mix({"Coal": 160.0, "Gas": 50.0, "Hydro": 290.0}, ember, T["C-DS-01"]).status == "fail"
    assert ds.check_shedding(0.0, 6e8, "no_shedding", T["C-DS-02"]).status == "pass"
    assert ds.check_shedding(1e5, 6e8, "shedding_not_caused_by_lines", T["C-DS-02"]).status == "warn"
    assert (
        ds.check_shedding(0.26 * 6e8, 6e8, "shedding_not_caused_by_lines", T["C-DS-02"]).status == "fail"
    )  # Brazil 2024
    assert ds.check_line_raises(1.5, 10.0, "l1", T["C-DS-03"]).status == "pass"
    assert ds.check_line_raises(6.0, 300.0, "l2", T["C-DS-03"]).status == "warn"  # Chinese remote nodes
    assert ds.check_resources(True, 30, 48, 3600, 43200, T["C-DS-04"]).status == "pass"
    assert ds.check_resources(True, 40, 48, 3600, 43200, T["C-DS-04"]).status == "warn"
    assert ds.check_resources(False, 1, 48, 1, 43200, T["C-DS-04"]).status == "fail"


def test_profile_threshold_override():
    from cgd.checks import limits
    from cgd.profile import new_profile

    profile = new_profile("BRA", "BR", "Brazil", [2020])
    profile.data["thresholds"] = {"C-RE-02": {"warn": 0.5}}
    assert limits(profile, "C-RE-02") == {"warn": 0.5, "fail": 0.5}
    assert re_.check_capacity_factor({"Wind": 0.21}, {"Wind": 0.40}, limits(profile, "C-RE-02")).status == "pass"


def test_fossil_co2_and_hydro_spill():
    from cgd.checks import dispatch as ds

    assert ds.check_fossil_co2(5340.0, 4646.0, T["C-DS-05"]).status == "warn"  # China 2020: +15%
    assert ds.check_fossil_co2(1086.0, 1097.0, T["C-DS-05"]).status == "pass"  # India 2020
    assert ds.check_fossil_co2(103.0, 49.0, T["C-DS-05"]).status == "fail"  # Brazil 2024
    assert ds.check_hydro_spill(32.3, 73.3, T["C-DS-06"]).status == "fail"  # India 2020: 44%
    assert ds.check_hydro_spill(1.0, 73.3, T["C-DS-06"]).status == "pass"
