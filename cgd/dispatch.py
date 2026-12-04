"""Stage `dispatch`: hourly least-cost dispatch, raising lines that force load shedding (D-DS-01..04).

A generator at every bus can shed load at the value of lost load. While load is shed, lines
are raised round by round: a line (or HVDC link) is raised when, in an hour with shedding,
its capacity price reaches `price_share` of VoLL. Fuel-cost differences never price a line
that high, so these are exactly the lines stopping power from reaching shed load. A line is
raised by `first_step` (doubling each time it is picked again, at most +100%), and a line
into a shedding bus at least by its share of that bus's peak shortfall. Unconnected parts
that shed get a new line to the nearest main-grid bus. Impedances are unchanged. It stops
when nothing is shed; when shedding remains but no line is congested by it (a shortage of
generation, not grid); after `max_rounds`; or in time to save results within the time budget
(`resources.dispatch.time`). After every round the raised limits are checkpointed, so an
interrupted run resumes there.
"""

import functools
import resource
import time
from dataclasses import dataclass

from . import checks
from .checks.dispatch import (
    check_fossil_co2,
    check_generation_mix,
    check_hydro_spill,
    check_line_raises,
    check_resources,
    check_shedding,
)
from .references import CARRIER_GROUP, References
from .types import StageResult
from .util import compute_budget, digest, haversine_km, load_json, save_json, stamp

SHED = "load shedding"  # carrier of the shedding generators
TOL_MWH = 1.0  # total shedding below this counts as none
NOISE_MW = 0.1  # shedding below this per bus-hour is solver noise


@dataclass
class RaiseOptions:
    """Line-raising settings, from the profile (D-DS-01, D-DS-03) and the dispatch's time budget."""

    voll: float
    price_share: float
    first_step: float
    max_rounds: int
    time_budget_hours: float


def add_shedding(n, voll):
    """A generator at every bus with load that can shed all of it, at the value of lost load."""
    peak = n.get_switchable_as_dense("Load", "p_set").T.groupby(n.loads.bus).sum().T.max()
    if SHED not in n.carriers.index:
        n.add("Carrier", SHED, co2_emissions=0.0)
    have = n.generators.bus[n.generators.carrier == SHED]
    new = peak.index.difference(have)
    n.madd(
        "Generator",
        new,
        suffix=f" {SHED}",
        bus=new,
        carrier=SHED,
        p_nom=peak[new].clip(lower=1) * 1.01,
        marginal_cost=voll,
    )
    n.generators.loc[n.generators.carrier == SHED, "marginal_cost"] = voll


def shed_by_bus(n, noise_mw=NOISE_MW):
    """MW shed per hour (rows) and bus (columns)."""
    gens = n.generators.index[n.generators.carrier == SHED]
    shed = n.generators_t.p[gens].clip(lower=0)
    shed = shed.where(shed >= noise_mw, 0.0)
    return shed.T.groupby(n.generators.bus[gens]).sum().T


def gurobi_session(wait_hours=6.0):
    """One Gurobi licence session for the whole stage; waits if all sessions are in use."""
    import gurobipy as gp

    give_up = time.monotonic() + wait_hours * 3600
    while True:
        try:
            return gp.Env()
        except gp.GurobiError as error:
            if time.monotonic() > give_up:
                raise
            print(f"[{stamp()}] no free Gurobi licence ({error}); retrying in 5 minutes", flush=True)
            time.sleep(300)


def optimize(n, solver, env, threads):
    """Least-cost dispatch with an interior-point solver; keeps line and link capacity prices."""
    if solver == "gurobi":
        options, extra = (
            {"Method": 2, "Crossover": 0, "BarConvTol": 1e-6, "Threads": threads, "Seed": 123},
            {"env": env},
        )
    else:
        options, extra = {"solver": "ipm", "run_crossover": "off", "threads": threads, "parallel": "on"}, {}
    status, condition = n.optimize(solver_name=solver, solver_options=options, io_api="direct", **extra)
    if status != "ok":
        raise RuntimeError(f"solver returned {status} / {condition}")
    for component, attr, series in [("Line", "s", n.lines_t), ("Link", "p", n.links_t)]:
        for bound in ["upper", "lower"]:
            name = f"{component}-fix-{attr}-{bound}"
            if name in n.model.constraints:
                series[f"mu_{bound}"] = n.model.constraints[name].dual.to_pandas()
    n.model = None


def shed_summary(n, label, seconds):
    """One solve's shedding: total, share of demand, hours, peak and the worst buses."""
    shed = shed_by_bus(n)
    total = shed.sum(axis=1)
    by_bus = shed.sum().sort_values(ascending=False)
    demand = n.get_switchable_as_dense("Load", "p_set").sum().sum()
    return {
        "label": label,
        "solve_seconds": round(seconds),
        "objective": float(n.objective),
        "shed_mwh": round(float(total.sum()), 1),
        "shed_share_of_demand": float(total.sum() / demand),
        "shed_mwh_incl_solver_noise": round(float(shed_by_bus(n, noise_mw=0).sum().sum()), 1),
        "shed_hours": int((total > 0).sum()),
        "peak_shed_mw": round(float(total.max()), 1),
        "shed_mwh_by_bus": by_bus[by_bus > 0].head(30).round(1).to_dict(),
    }


def congested_by_shedding(solved, component, hours, threshold):
    """Lines (or HVDC links) whose capacity price reaches `threshold` in an hour with shedding."""
    import pandas as pd

    if component == "Line":
        names, prices = solved.lines.index, solved.lines_t
    else:
        names, prices = solved.links.index[solved.links.carrier == "DC"], solved.links_t
    if not len(names):
        return pd.Index([])
    price = sum(
        prices[f"mu_{bound}"].reindex(index=hours, columns=names).abs().fillna(0)
        for bound in ["upper", "lower"]
        if f"mu_{bound}" in prices
    )
    if isinstance(price, int):  # no prices stored: nothing is congested
        return pd.Index([])
    return names[price.max() >= threshold]


def raise_branches(n, component, names, peak_shed, times_raised, step):
    """Raise each named line (or link) by `step`, doubling when raised again (at most +100%), and a
    line into a shedding bus at least by its share of that bus's peak shortfall. Returns MW-km added."""
    import numpy as np

    static = n.lines if component == "Line" else n.links
    capacity, usable = ("s_nom", static.s_max_pu) if component == "Line" else ("p_nom", static.p_max_pu)
    into_bus = {}
    for name in names:
        for bus in (static.at[name, "bus0"], static.at[name, "bus1"]):
            if bus in peak_shed.index:
                into_bus[bus] = into_bus.get(bus, 0.0) + static.at[name, capacity]
    added = 0.0
    for name in names:
        times_raised[name] += 1
        now = float(static.at[name, capacity])
        new = now * (1 + min(step * 2 ** (times_raised[name] - 1), 1.0))
        for bus in (static.at[name, "bus0"], static.at[name, "bus1"]):
            if into_bus.get(bus):
                new = max(new, now + peak_shed[bus] * now / into_bus[bus] / usable[name])
        static.at[name, capacity] = float(np.ceil(new))
        added += (static.at[name, capacity] - now) * static.at[name, "length"]
    return added


def median_per_km(n, attr):
    """The median of a line attribute (x, r) per km of line: typical impedance for a new line."""
    return float((n.lines[attr] / n.lines.length.clip(lower=1)).median())


def connect_islands(n, peak_shed):
    """A new line from each unconnected part that sheds to the nearest main-grid bus (1.25 x
    straight-line length, sized for 1.25 x the shortfall, typical impedance per km)."""
    import networkx as nx
    import numpy as np

    graph = nx.Graph()
    graph.add_nodes_from(n.buses.index)
    graph.add_edges_from(zip(n.lines.bus0, n.lines.bus1, strict=True))
    graph.add_edges_from(zip(n.links.bus0, n.links.bus1, strict=True))
    parts = sorted(nx.connected_components(graph), key=len, reverse=True)
    main, added = list(parts[0]), []
    for part in parts[1:]:
        short = [b for b in part if b in peak_shed.index]
        if not short:
            continue
        bus = max(short, key=lambda b: peak_shed[b])
        km = haversine_km(n.buses.x[bus], n.buses.y[bus], n.buses.x[main].to_numpy(), n.buses.y[main].to_numpy())
        to, length = main[int(np.argmin(km))], max(1.25 * float(np.min(km)), 1.0)
        s_max_pu = float(n.lines.s_max_pu.median())
        name = f"connector {bus} - {to}"
        n.add(
            "Line",
            name,
            bus0=bus,
            bus1=to,
            carrier="AC",
            length=length,
            s_max_pu=s_max_pu,
            s_nom=float(np.ceil(1.25 * peak_shed[short].sum() / s_max_pu)),
            x=median_per_km(n, "x") * length,
            r=median_per_km(n, "r") * length,
        )
        added.append(name)
    return added


def line_use(network):
    """Each line's and link's peak flow as a share of its usable capacity."""
    import pandas as pd

    return pd.concat(
        [
            network.lines_t.p0.abs().max() / (network.lines.s_nom * network.lines.s_max_pu),
            network.links_t.p0.abs().max() / (network.links.p_nom * network.links.p_max_pu),
        ]
    )


class Checkpoint:
    """The raising state after each round: the network with raised limits and the bookkeeping."""

    def __init__(self, folder, identity):
        self.folder, self.identity = folder, identity
        self.state_file, self.network_file = folder / "checkpoint.json", folder / "checkpoint_network.nc"

    def load(self):
        """The saved network and state, or None if there is no checkpoint for this run."""
        import pandas as pd
        import pypsa

        state = load_json(self.state_file)
        if not state or state.get("identity") != self.identity or not self.network_file.exists():
            return None
        state["times_raised"] = {c: pd.Series(v, dtype=int) for c, v in state["times_raised"].items()}
        state["use_before"] = pd.Series(state["use_before"], dtype=float)
        return pypsa.Network(self.network_file), state

    def save(self, n, state):
        """Save the network with its raised limits and the bookkeeping."""
        n.export_to_netcdf(self.network_file)
        save_json(
            self.state_file,
            {
                **state,
                "identity": self.identity,
                "times_raised": {c: s.to_dict() for c, s in state["times_raised"].items()},
                "use_before": state["use_before"].to_dict(),
            },
        )

    def clear(self):
        """Delete the checkpoint once the stage has finished."""
        self.state_file.unlink(missing_ok=True)
        self.network_file.unlink(missing_ok=True)


def raise_lines(n, solve, opts, summary, checkpoint):
    """Raise the lines that stop power reaching shed load, round by round, until none is shed.

    Returns (last solved network, table of raised lines with their peak use before and after).
    """
    import pandas as pd

    started = time.monotonic()
    before = {"Line": n.lines.s_nom.copy(), "Link": n.links.p_nom.copy()}
    resumed = checkpoint.load()
    if resumed:
        n, state = resumed
        print(f"[{stamp()}] resuming after round {state['rounds'][-1]['round'] if state['rounds'] else 0}", flush=True)
    else:
        state = {
            "rounds": [],
            "connectors": [],
            "use_before": None,
            "times_raised": {"Line": pd.Series(0, index=n.lines.index), "Link": pd.Series(0, index=n.links.index)},
        }
    solved = n.copy()
    solve(solved, f"round_{len(state['rounds'])}" if state["rounds"] else "original_limits")
    if state["use_before"] is None:
        state["use_before"] = line_use(solved)
    threshold, stop = opts.price_share * opts.voll, "max_rounds"
    for k in range(len(state["rounds"]) + 1, opts.max_rounds + 1):
        shed = shed_by_bus(solved)
        if shed.sum().sum() <= TOL_MWH:
            stop = "no_shedding"
            break
        if time.monotonic() - started + 1.2 * summary["stages"][-1]["solve_seconds"] > opts.time_budget_hours * 3600:
            stop = "time_budget"
            break
        hours = shed.index[shed.sum(axis=1) > 0]
        peak_shed = shed.loc[hours].max()
        peak_shed = peak_shed[peak_shed > 0]
        congested = {c: congested_by_shedding(solved, c, hours, threshold) for c in ["Line", "Link"]}
        new_lines = connect_islands(n, peak_shed)
        if not len(congested["Line"]) and not len(congested["Link"]) and not new_lines:
            stop = "shedding_not_caused_by_lines"
            break
        for name in new_lines:
            state["times_raised"]["Line"][name] = 0
        state["connectors"] += new_lines
        added = sum(
            raise_branches(n, c, congested[c], peak_shed, state["times_raised"][c], opts.first_step)
            for c in ["Line", "Link"]
        )
        state["rounds"].append(
            {
                "round": k,
                "shed_mwh": round(float(shed.sum().sum()), 1),
                "lines_raised": len(congested["Line"]),
                "links_raised": len(congested["Link"]),
                "lines_added": len(new_lines),
                "added_gw_km": round(added / 1e3, 1),
            }
        )
        print(f"[{stamp()}] {state['rounds'][-1]}", flush=True)
        checkpoint.save(n, state)
        solved = n.copy()
        solve(solved, f"round_{k}")
    summary["line_raising"] = {
        "rounds": state["rounds"],
        "stop": stop,
        "price_threshold": threshold,
        "minutes": round((time.monotonic() - started) / 60),
        "step": opts.first_step,
    }
    return n, solved, raised_table(n, before, state, solved)


def raised_table(n, before, state, solved):
    """Each raised or added line: limit before/after, times raised, MW-km added, peak use before/after."""
    import pandas as pd

    rows = []
    for component, now in [("Line", n.lines.s_nom), ("Link", n.links.p_nom)]:
        static = n.lines if component == "Line" else n.links
        old = before[component].reindex(now.index).fillna(0)
        for name in now.index[(now - old).abs() > 0.5]:
            rows.append(
                {
                    "component": "new line" if name in state["connectors"] else component,
                    "name": name,
                    "bus0": static.at[name, "bus0"],
                    "bus1": static.at[name, "bus1"],
                    "length_km": round(static.at[name, "length"], 1),
                    "limit_before_mw": round(old[name], 1),
                    "limit_after_mw": now[name],
                    "times_raised": int(state["times_raised"][component].get(name, 0)),
                }
            )
    table = pd.DataFrame(
        rows,
        columns=["component", "name", "bus0", "bus1", "length_km", "limit_before_mw", "limit_after_mw", "times_raised"],
    )
    table["increase_mw_km"] = (table.limit_after_mw - table.limit_before_mw) * table.length_km
    table["peak_use_before"] = table.name.map(state["use_before"])
    table["peak_use_after"] = table.name.map(line_use(solved))
    return table.sort_values("increase_mw_km", ascending=False)


def generation_by_group(n):
    """Dispatched TWh by Ember category (shedding excluded; storage counts its net output)."""
    gen = n.generators_t.p.sum().groupby(n.generators.carrier.map(CARRIER_GROUP)).sum()
    if len(n.storage_units):
        hydro = n.storage_units_t.p.sum().groupby(n.storage_units.carrier).sum()
        gen["Hydro"] = gen.get("Hydro", 0.0) + float(hydro.get("hydro", 0.0))
    return {g: float(v) / 1e6 for g, v in gen.items()}


def co2_mt(n):
    """CO2 of the dispatch (Mt): each generator's output / efficiency x its carrier's emission factor."""
    g = n.generators
    factor = g.carrier.map(n.carriers.co2_emissions).fillna(0.0)
    eff = g.efficiency.where(g.efficiency > 0, 1.0)
    weights = n.snapshot_weightings.generators
    energy = n.generators_t.p.reindex(columns=g.index).fillna(0.0).mul(weights, axis=0).sum()
    return float((energy / eff * factor).sum()) / 1e6


def hydro_spill_twh(n):
    """(spilled, inflow) TWh of the reservoir hydro (carrier 'hydro') in a solved network."""
    su = n.storage_units.index[n.storage_units.carrier == "hydro"]
    weights = n.snapshot_weightings.stores
    t = n.storage_units_t
    inflow = t.inflow.reindex(columns=su).fillna(0.0).mul(weights, axis=0).sum().sum() if len(su) else 0.0
    spill = (
        t.spill.reindex(columns=su).fillna(0.0).mul(weights, axis=0).sum().sum()
        if len(su) and "spill" in t and not t.spill.empty
        else 0.0
    )
    return float(spill) / 1e6, float(inflow) / 1e6


def run(profile, year, paths, hours=None, network=None):
    """Run the dispatch stage for one year; `hours` and `network` are for testing."""
    import pypsa

    folder = paths.year_dir / "dispatch"
    source = network or paths.year_dir / "network_pypsa_earth.nc"
    threads, mem_limit, limit_h = compute_budget(profile, "dispatch")
    opts = RaiseOptions(
        profile.get("dispatch.voll"),
        profile.get("dispatch.line_raising.price_share"),
        profile.get("dispatch.line_raising.first_step"),
        profile.get("dispatch.line_raising.max_rounds"),
        max(limit_h - 0.75, 0.25),
    )
    solver = profile.get("dispatch.solver")
    summary = {"network": str(source), "solver": solver, "voll": opts.voll, "started_utc": stamp(), "stages": []}
    started = time.monotonic()
    n = pypsa.Network(source)
    if hours:
        n.set_snapshots(n.snapshots[:hours])
    add_shedding(n, opts.voll)
    env = gurobi_session() if solver == "gurobi" else None
    status_file = folder / "dispatch_status.json"

    def solve(network_, label):
        """Solve one network and record its shedding summary."""
        start = time.monotonic()
        optimize(network_, solver, env, threads)
        summary["stages"].append(shed_summary(network_, label, time.monotonic() - start))
        save_json(status_file, summary)
        last = summary["stages"][-1]
        print(f"[{stamp()}] {label}: shed {last['shed_mwh']:.0f} MWh in {last['shed_hours']} h", flush=True)

    identity = {
        "network": digest(source),
        "hours": hours,
        "voll": opts.voll,
        "price_share": opts.price_share,
        "first_step": opts.first_step,
        "solver": solver,
        "threads": threads,
    }
    checkpoint = Checkpoint(folder, identity)
    folder.mkdir(parents=True, exist_ok=True)
    n, solved, raised = raise_lines(n, solve, opts, summary, checkpoint)
    outputs = {"dispatch_status": status_file}
    (folder / "line_adjustments.csv").unlink(missing_ok=True)
    if len(raised):
        raised.to_csv(folder / "line_adjustments.csv", index=False)
        outputs["line_adjustments"] = folder / "line_adjustments.csv"
    if not hours:
        n.export_to_netcdf(folder / "network_dispatch.nc")  # raised limits + shedding generators
        solved.export_to_netcdf(folder / "dispatch_solved.nc")  # the hourly dispatch
        outputs.update(network_dispatch=folder / "network_dispatch.nc", dispatch_solved=folder / "dispatch_solved.nc")
    checkpoint.clear()
    last = summary["stages"][-1]
    demand_mwh = float(solved.get_switchable_as_dense("Load", "p_set").sum().sum())
    lines_only = raised[raised.component != "new line"]
    ratios = (lines_only.limit_after_mw / lines_only.limit_before_mw.clip(lower=1e-9)) if len(lines_only) else None
    worst = lines_only.name.iloc[int(ratios.to_numpy().argmax())] if ratios is not None else None
    summary.update(
        lines_raised=int((raised.component == "Line").sum()),
        links_raised=int((raised.component == "Link").sum()),
        lines_added=int((raised.component == "new line").sum()),
        added_gw_km=round(float(raised.increase_mw_km.sum()) / 1e3, 1),
        final_shed_mwh=last["shed_mwh"],
        shed_free=last["shed_mwh"] <= TOL_MWH,
        finished_utc=stamp(),
    )
    save_json(status_file, summary)
    peak_mem = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6  # kB -> GB on Linux
    lim = functools.partial(checks.limits, profile)
    refs = References(profile.iso3)
    results = [
        check_generation_mix(generation_by_group(solved), refs.generation(year) if not hours else {}, lim("C-DS-01")),
        check_shedding(last["shed_mwh"], demand_mwh, summary["line_raising"]["stop"], lim("C-DS-02")),
        check_line_raises(
            float(ratios.max()) if ratios is not None else 1.0, summary["added_gw_km"], worst, lim("C-DS-03")
        ),
        check_resources(True, peak_mem, mem_limit, time.monotonic() - started, limit_h * 3600, lim("C-DS-04")),
        check_fossil_co2(co2_mt(solved), refs.fossil_emissions_mt(year) if not hours else None, lim("C-DS-05")),
        check_hydro_spill(*hydro_spill_twh(solved), lim("C-DS-06")),
    ]
    brief = {
        k: summary[k]
        for k in ["lines_raised", "links_raised", "lines_added", "added_gw_km", "final_shed_mwh", "shed_free"]
    }
    brief.update(
        first_shed_mwh=summary["stages"][0]["shed_mwh"],
        rounds=len(summary["line_raising"]["rounds"]),
        stop=summary["line_raising"]["stop"],
        objective=last["objective"],
        peak_memory_gb=round(peak_mem, 1),
        hours_run=round((time.monotonic() - started) / 3600, 2),
    )
    return StageResult(
        outputs=outputs,
        summary=brief,
        checks=results,
        provenance={"inputs": {"network": source}, "sources": dict(refs.used), "solver": solver},
    )
