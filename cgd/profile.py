"""The country profile: every parameter of one country's build, with its schema.

Each field has a default, bounds, the decision (docs/decisions.md) that governs it and a
one-line description that the report reuses. A value different from the default must be
covered by a decision record (see decisions.py). Some defaults depend on the country
(the weather box, the renewable carriers); tools compute them and store them under
`derived:`, and that computed value then counts as the default.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from .util import digest_text

REQUIRED, DERIVED = "<required>", "<derived>"


@dataclass(frozen=True)
class Field:
    """One profile setting: default, kind, bounds or choices, governing decision, description."""

    path: str
    default: object
    kind: str  # int float bool str choice years box list mapping resources
    decision: str | None
    doc: str
    lo: float | None = None
    hi: float | None = None
    choices: tuple = ()
    nullable: bool = False


F = Field
SCHEMA = [
    F("country.iso3", REQUIRED, "str", None, "ISO 3166 alpha-3 code"),
    F("country.iso2", REQUIRED, "str", None, "ISO 3166 alpha-2 code (PyPSA-Earth's country key)"),
    F("country.name", REQUIRED, "str", None, "country name"),
    F("years", REQUIRED, "years", None, "calendar years to build"),
    F(
        "anchor_year",
        None,
        "int",
        "D-GR-04",
        "year whose grid and clustering all years share (default: first year)",
        1990,
        2100,
        nullable=True,
    ),
    F("weather.box", DERIVED, "box", "D-WX-01", "weather box in degrees: country bounds + 1 degree, 0.3-degree grid"),
    F("weather.source", "ncar_era5", "choice", "D-WX-02", "ERA5 source", choices=("ncar_era5", "copernicus_cds")),
    F(
        "grid.nodes",
        50,
        "nodes",
        "D-GR-01",
        "number of network nodes after clustering, or 'all' to keep every simplified bus (full resolution)",
        2,
        20000,
    ),
    F("grid.merge_converter_buses", True, "bool", "D-GR-02", "merge HVDC converter buses into their AC bus"),
    F(
        "grid.isolated_grids",
        "merge",
        "choice",
        "D-GR-03",
        "small isolated grids: merge into the backbone, keep, or drop",
        choices=("merge", "keep", "drop"),
    ),
    F(
        "grid.merge_isolated_below_load_share",
        0.02,
        "float",
        "D-GR-03",
        "isolated grids below this share of national load are merged (or dropped)",
        0.0,
        0.2,
    ),
    F("grid.line_s_max_pu", 0.7, "float", "D-GR-06", "usable share of each line's thermal rating", 0.5, 1.0),
    F(
        "grid.cross_border",
        "none",
        "choice",
        "D-GR-07",
        "cross-border trade: none; Ember's annual net imports "
        "(or exports) as a flat flow at the import buses; or the same spread over all buses by demand",
        choices=("none", "ember_net_imports", "ember_net_trade_by_demand"),
    ),
    F("grid.import_buses", [], "list", "D-GR-07", "buses where net imports enter (equal split)"),
    F(
        "demand.source",
        "demandcast",
        "choice",
        "D-DM-01",
        "hourly demand source",
        choices=("demandcast", "national_hourly"),
    ),
    F(
        "demand.national_source",
        None,
        "str",
        "D-DM-01",
        "registry id of a national hourly demand series (columns time, mw)",
        nullable=True,
    ),
    F(
        "demand.gadm_level",
        2,
        "choice",
        "D-DM-02",
        "GADM level of the units whose population (40%) and GDP (60%) split demand over nodes",
        choices=(1, 2, 3),
    ),
    F(
        "demand.max_tail_gap_hours",
        12,
        "int",
        "D-DM-03",
        "longest end-of-source gap that is filled (longer: stop)",
        0,
        48,
    ),
    F(
        "demand.beyond_source",
        "previous_year",
        "choice",
        "D-DM-04",
        "years after the demand source ends",
        choices=("previous_year", "scale_to_ember"),
    ),
    F(
        "demand.annual_level",
        "as_source",
        "choice",
        "D-DM-05",
        "annual demand level",
        choices=("as_source", "scale_to_ember", "scale_to_national"),
    ),
    F("plants.relabel_bio", True, "bool", "D-PL-02", "relabel Solid Biomass/Biogas/Waste as Bioenergy"),
    F("plants.fuel_from_name", True, "bool", "D-PL-03", "a thermal plant's name overrides a contradicting fuel"),
    F(
        "plants.duplicate_km",
        5.0,
        "float",
        "D-PL-04",
        "drop old-database plants within this distance of a GEM plant of the same fuel (0: off)",
        0.0,
        50.0,
    ),
    F(
        "plants.status_filter",
        None,
        "str",
        "D-PL-01",
        "extra pandas query on the plant list (e.g. status)",
        nullable=True,
    ),
    F(
        "plants.totals_reference",
        "ember",
        "choice",
        "D-PL-05",
        "reference that fleet totals are scaled to",
        choices=("ember", "national", "none"),
    ),
    F("plants.max_scale_up", 1.5, "float", "D-PL-05", "largest upward scaling of a fuel's fleet", 1.0, 5.0),
    F(
        "plants.pumped_storage",
        "as_matched",
        "choice",
        "D-PL-06",
        "pumped storage capacity",
        choices=("as_matched", "cap_to_reference"),
    ),
    F("plants.outages", "none", "choice", "D-PL-07", "plant availability", choices=("none", "derate_by_fuel")),
    F(
        "plants.imputed_date_min_plants",
        5,
        "int",
        "D-PL-08",
        "a non-integer DateIn shared by this many plants of one "
        "fuel is powerplantmatching's filled-in mean and is flagged DateIn_imputed",
        2,
        1000,
    ),
    F(
        "plants.bioenergy_availability",
        "full",
        "choice",
        "D-PL-09",
        "biomass availability: full, or a constant "
        "availability so available energy equals Ember's bioenergy generation",
        choices=("full", "ember_generation"),
    ),
    F(
        "plants.forced_outage_rates",
        {},
        "mapping",
        "D-PL-07",
        "forced-outage rate by carrier (0-0.5), used with derate_by_fuel",
    ),
    F(
        "renewables.carriers",
        DERIVED,
        "list",
        "D-RE-03",
        "renewable carriers built (offshore wind if the country has any)",
    ),
    F(
        "renewables.capacity_reference",
        "ember",
        "choice",
        "D-RE-01",
        "solar/wind capacity after IRENA's estimate",
        choices=("ember", "irena_only", "national"),
    ),
    F(
        "renewables.capacity_factors",
        "as_weather",
        "choice",
        "D-RE-02",
        "solar/wind capacity factors",
        choices=("as_weather", "scale_to_ember"),
    ),
    F(
        "hydro.energy_reference",
        "ember_monthly",
        "choice",
        "D-HY-01",
        "monthly hydro energy is scaled to",
        choices=("ember_monthly", "irena_annual", "national_monthly"),
    ),
    F(
        "hydro.irena_normalization_year",
        None,
        "int",
        "D-HY-02",
        "IRENA year for PyPSA-Earth's hydro magnitudes (default: min(year, last IRENA generation year))",
        2000,
        2100,
        nullable=True,
    ),
    F(
        "hydro.inflow_placement",
        "within_turbine_capacity",
        "choice",
        "D-HY-04",
        "each month, reservoir inflow above "
        "what a unit's turbines can pass moves to units with room (as_weather: PyPSA-Earth's split, which spills)",
        choices=("within_turbine_capacity", "as_weather"),
    ),
    F(
        "hydro.turbine_share",
        0.9,
        "float",
        "D-HY-04",
        "share of its turbines' monthly capacity a reservoir is given",
        0.5,
        1.0,
    ),
    F(
        "hydro.reservoir_hours",
        None,
        "float",
        "D-HY-03",
        "reservoir storage hours where unknown (default: PyPSA-Earth's 6 h)",
        1.0,
        10000.0,
        nullable=True,
    ),
    F("dispatch.voll", 10000.0, "float", "D-DS-01", "value of lost load per MWh", 100.0, 1e6),
    F("dispatch.shedding_target", "zero", "choice", "D-DS-02", "shedding target for line raising", choices=("zero",)),
    F(
        "dispatch.line_raising.price_share",
        0.1,
        "float",
        "D-DS-03",
        "raise lines priced at this share of VoLL in shedding hours",
        0.01,
        1.0,
    ),
    F(
        "dispatch.line_raising.first_step",
        0.25,
        "float",
        "D-DS-03",
        "first raise (doubles when repeated, max +100%)",
        0.05,
        1.0,
    ),
    F("dispatch.line_raising.max_rounds", 15, "int", "D-DS-03", "most raising rounds", 0, 50),
    F(
        "dispatch.solver",
        "gurobi",
        "choice",
        "D-DS-04",
        "LP solver (interior point, no crossover)",
        choices=("gurobi", "highs"),
    ),
    F(
        "dispatch.cost_year",
        2020,
        "choice",
        "D-DS-05",
        "technology-data cost year for fuel and O&M costs",
        choices=(2020, 2025, 2030),
    ),
    F(
        "dispatch.fuel_prices",
        "technology_data",
        "choice",
        "D-DS-05",
        "fuel prices: technology-data's single "
        "price, or each month's market price (TTF gas, South African coal, Brent; World Bank Pink Sheet)",
        choices=("technology_data", "market_monthly"),
    ),
    F(
        "dispatch.carbon_price",
        "none",
        "choice",
        "D-DS-05",
        "carbon price in the marginal cost: none, or each "
        "month's EU ETS allowance price (EEX auctions; needs market_monthly fuel prices)",
        choices=("none", "eu_ets_monthly"),
    ),
    F("thresholds", {}, "mapping", None, "overrides of docs/checks.md thresholds, {check: {warn: x, fail: y}}"),
    F(
        "resources",
        {},
        "resources",
        None,
        "compute budget (cpus, mem, time) for build and dispatch, sized by the survey",
    ),
    F("decisions", [], "list", None, "ids of the decision records in force"),
    F("derived", {}, "mapping", None, "country-dependent defaults computed by the tools"),
]
FIELDS = {f.path: f for f in SCHEMA}
DEFAULT_RESOURCES = {  # compute budget per kind; capped by the machine at run time
    "build": {"cpus": 8, "mem": "64G", "time": "12:00:00"},  # Snakemake cores and memory
    "dispatch": {"cpus": 8, "mem": "48G", "time": "12:00:00"},  # solver threads, memory, time budget
}


class ProfileError(ValueError):
    """A profile that does not validate; the message lists every problem."""


def get_path(data, path, default=None):
    """The value at a dotted path in nested dicts, or `default`."""
    node = data
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def set_path(data, path, value):
    """Set the value at a dotted path, creating dicts on the way."""
    *parents, last = path.split(".")
    node = data
    for key in parents:
        node = node.setdefault(key, {})
    node[last] = value


def check_value(field, value):
    """None if value fits the field, else a short reason."""
    if value is None:
        return None if field.nullable or field.default in (None, DERIVED) else "must be set"
    k = field.kind
    if k == "nodes":
        if value == "all":
            return None
        k = "int"
    if k == "bool" and not isinstance(value, bool):
        return "must be true or false"
    if k in ("int", "float") and (
        isinstance(value, bool) or not isinstance(value, (int, float)) or (k == "int" and not float(value).is_integer())
    ):
        return f"must be {'an integer' if k == 'int' else 'a number'}"
    if k in ("int", "float") and not (field.lo <= value <= field.hi):
        return f"{value} outside [{field.lo}, {field.hi}]"
    if k == "choice" and value not in field.choices:
        return f"{value!r} not one of {list(field.choices)}"
    if k == "str" and not isinstance(value, str):
        return "must be text"
    if k == "years" and not (
        isinstance(value, list) and value and all(isinstance(y, int) for y in value) and value == sorted(set(value))
    ):
        return "must be a sorted list of distinct years"
    if k == "box":
        try:
            (x0, x1), (y0, y1) = value["x"], value["y"]
        except (KeyError, TypeError, ValueError):
            return "must be {x: [west, east], y: [south, north]}"
        if not (-180 <= x0 < x1 <= 180 and -90 <= y0 < y1 <= 90):
            return "corners out of order or range"
    if k in ("list",) and not isinstance(value, list):
        return "must be a list"
    if k in ("mapping", "resources") and not isinstance(value, dict):
        return "must be a mapping"
    return None


def check_extra(data):
    """Cross-field rules the per-field bounds cannot express."""
    problems = []
    years, anchor = data.get("years") or [], data.get("anchor_year")
    if anchor is not None and anchor not in years:
        problems.append(f"anchor_year {anchor} is not one of the years")
    if get_path(data, "plants.outages") == "derate_by_fuel" and not get_path(data, "plants.forced_outage_rates"):
        problems.append("plants.outages=derate_by_fuel needs plants.forced_outage_rates")
    for carrier, rate in (get_path(data, "plants.forced_outage_rates") or {}).items():
        if not (isinstance(rate, (int, float)) and 0 <= rate <= 0.5):
            problems.append(f"plants.forced_outage_rates.{carrier}={rate} outside [0, 0.5]")
    if get_path(data, "grid.cross_border") != "none" and not get_path(data, "grid.import_buses"):
        problems.append("grid.cross_border needs grid.import_buses")
    if get_path(data, "demand.source") == "national_hourly" and not get_path(data, "demand.national_source"):
        problems.append("demand.source=national_hourly needs demand.national_source")
    from .checks import THRESHOLDS

    for check, override in (data.get("thresholds") or {}).items():
        if check not in THRESHOLDS:
            problems.append(f"thresholds: unknown check {check}")
        elif not isinstance(override, dict) or not set(override) <= {"warn", "fail"}:
            problems.append(f"thresholds.{check} must be {{warn: x, fail: y}}")
    for kind, spec in (data.get("resources") or {}).items():
        if kind not in DEFAULT_RESOURCES or not isinstance(spec, dict) or not set(spec) <= {"cpus", "mem", "time"}:
            problems.append(f"resources.{kind} must be one of {list(DEFAULT_RESOURCES)} with cpus/mem/time")
    return problems


def unknown_keys(data, prefix=""):
    """Keys in the YAML that the schema does not know (likely typos)."""
    found = []
    for key, value in data.items():
        path = f"{prefix}{key}"
        if path in FIELDS:
            continue
        if isinstance(value, dict) and any(p.startswith(path + ".") for p in FIELDS):
            found += unknown_keys(value, path + ".")
        else:
            found.append(path)
    return found


class Profile:
    """A validated profile. Read values with profile.get('plants.duplicate_km')."""

    def __init__(self, data, path=None):
        self.data, self.path = data, path

    def get(self, path):
        """A value by dotted path; a derived default when the profile leaves it unset."""
        value = get_path(self.data, path)
        if value is None and FIELDS.get(path) and FIELDS[path].default == DERIVED:
            value = (self.data.get("derived") or {}).get(path)
        return value

    @property
    def iso3(self):
        """The country's ISO 3166 alpha-3 code."""
        return self.data["country"]["iso3"]

    @property
    def iso2(self):
        """The country's ISO 3166 alpha-2 code."""
        return self.data["country"]["iso2"]

    @property
    def name(self):
        """The country's name."""
        return self.data["country"]["name"]

    @property
    def years(self):
        """The years to build."""
        return list(self.data["years"])

    @property
    def anchor(self):
        """The anchor year (default: the first year)."""
        return self.data.get("anchor_year") or self.years[0]

    def resources(self, kind):
        """The compute budget of a kind (build, dispatch), defaults filled in."""
        return {**DEFAULT_RESOURCES[kind], **(self.data.get("resources") or {}).get(kind, {})}

    def default_of(self, path):
        """The default of a field: the schema's, or the derived value for country-dependent ones."""
        field = FIELDS[path]
        if field.default == DERIVED:
            return (self.data.get("derived") or {}).get(path)
        return field.default

    def non_default(self):
        """{path: value} of every modelling field whose value differs from its default."""
        diff = {}
        for f in SCHEMA:
            if f.decision is None and f.path != "anchor_year":
                continue
            value = get_path(self.data, f.path)
            default = self.default_of(f.path)
            if f.path == "anchor_year" and value in (None, self.years[0]):
                continue
            if value is not None and value != default:
                diff[f.path] = value
        if self.data.get("thresholds"):
            diff["thresholds"] = self.data["thresholds"]
        return diff

    def hash(self):
        """A hash of the modelling content (resources excluded: they do not change results)."""
        content = {k: v for k, v in self.data.items() if k not in ("resources",)}
        return digest_text(json.dumps(content, sort_keys=True, default=str))[:16]


def with_defaults(raw):
    """A deep copy of a raw profile with every missing default filled in."""
    data = json.loads(json.dumps(raw))  # deep copy
    for f in SCHEMA:
        if get_path(data, f.path) is None and f.default not in (REQUIRED, DERIVED):
            set_path(data, f.path, json.loads(json.dumps(f.default)))
    return data


def validate(data):
    """All problems with a profile's content, as sentences (empty list: valid)."""
    problems = [f"unknown setting {k}" for k in unknown_keys(data)]
    for f in SCHEMA:
        value = get_path(data, f.path)
        if f.default == REQUIRED and value is None:
            problems.append(f"{f.path} is required")
            continue
        if value is None and f.default == DERIVED:
            value = (data.get("derived") or {}).get(f.path)
        reason = check_value(f, value)
        if reason:
            problems.append(f"{f.path}: {reason}")
    return problems + check_extra(data)


def load_profile(path):
    """Read, complete with defaults, and validate a profile.yaml (raises ProfileError)."""
    import yaml

    path = Path(path)
    if not path.exists():
        raise ProfileError(f"No profile at {path}; create one with `cgd new <ISO3>`")
    data = with_defaults(yaml.safe_load(path.read_text()) or {})
    problems = validate(data)
    if problems:
        raise ProfileError(f"{path}: " + "; ".join(problems))
    return Profile(data, path)


def new_profile(iso3, iso2, name, years):
    """A profile with every default, for `cgd new`."""
    return Profile(
        with_defaults({"country": {"iso3": iso3.upper(), "iso2": iso2.upper(), "name": name}, "years": list(years)})
    )


def _flow(value):
    import yaml

    return yaml.safe_dump(value, default_flow_style=True, sort_keys=False, width=1000).strip().removesuffix("\n...")


def dump(profile):
    """The profile as YAML, with each field's decision and description as a comment.

    Comments come from the schema, so rewriting the file (e.g. after a decision) never
    loses them. Fields equal to their default are written too, so the file is complete.
    """
    lines = [
        "# Country profile: every parameter of one country's build (written by cgd).",
        "# A value different from its default needs a decision record listed in `decisions:`.",
        "# Edit through `cgd decide`, which records why; descriptions come from cgd/profile.py.",
    ]

    def emit(node, prefix, indent):
        """Write one level of the YAML, with each field's comment."""
        for key, value in node.items():
            path = f"{prefix}{key}"
            field = FIELDS.get(path)
            pad = "  " * indent
            nested = isinstance(value, dict) and field is None and any(p.startswith(path + ".") for p in FIELDS)
            if nested:
                lines.append(f"{pad}{key}:")
                emit(value, path + ".", indent + 1)
                continue
            note = ""
            if field:
                tag = f"{field.decision}: " if field.decision else ""
                note = f"  # {tag}{field.doc}"
            lines.append(f"{pad}{key}: {_flow(value)}{note}")

    order = [
        "country",
        "years",
        "anchor_year",
        "weather",
        "grid",
        "demand",
        "plants",
        "renewables",
        "hydro",
        "dispatch",
        "thresholds",
        "resources",
        "decisions",
        "derived",
    ]
    data = profile.data
    for top in order + [k for k in data if k not in order]:
        if top in data:
            emit({top: data[top]}, "", 0)
    return "\n".join(lines) + "\n"


def save_profile(profile, path=None):
    """Validate the profile and write it as commented YAML; returns the path."""
    path = Path(path or profile.path)
    problems = validate(profile.data)
    if problems:
        raise ProfileError("; ".join(problems))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump(profile))
    profile.path = path
    return path
