"""The shapes every stage shares: StageResult, CheckResult and Paths."""

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

STAGES = ["weather", "grid", "demand", "plants", "network", "renewables", "hydro", "assemble", "dispatch"]
BUILD_STAGES = STAGES[1:8]  # `cgd build` runs these in order


@dataclass
class CheckResult:
    """One comparison of a model number with an independent reference."""

    id: str  # e.g. "C-PL-02"
    status: Literal["pass", "warn", "fail"]
    value: float | None
    reference: float | None
    threshold: str  # e.g. "warn ±10%, fail ±30%"
    message: str  # one plain sentence with the numbers
    decisions: list = field(default_factory=list)  # decision ids that address it
    detail: dict = field(default_factory=dict)  # small extra numbers (per fuel, per node)

    def to_dict(self):
        """The check as a JSON-ready dict."""
        return asdict(self)


@dataclass
class StageResult:
    """What a stage returns: artifacts, a short summary, its checks and provenance."""

    outputs: dict  # name -> Path of artifacts written
    summary: dict  # <= ~40 numbers the agent needs
    checks: list = field(default_factory=list)  # CheckResult
    provenance: dict = field(default_factory=dict)  # inputs (name -> path) and extra facts

    def to_dict(self):
        """The result as a JSON-ready dict."""
        return {
            "outputs": {k: str(v) for k, v in self.outputs.items()},
            "summary": self.summary,
            "checks": [c.to_dict() for c in self.checks],
            "provenance": self.provenance,
        }


class Paths:
    """Where everything for one country (and optionally one year) lives."""

    def __init__(self, settings, iso3, year=None):
        self.settings, self.iso3, self.year = settings, iso3.upper(), year
        self.country = Path(settings.countries) / self.iso3  # in git
        self.profile = self.country / "profile.yaml"
        self.decisions = self.country / "decisions"
        self.proposals = self.country / "proposals"
        self.log = self.country / "LOG.md"
        self.out = Path(settings.out) / self.iso3  # large outputs
        self.weather = self.out / "weather"
        self.reference = self.out / "reference"  # survey tables
        self.report = self.out / "report"
        self.logs = self.out / "logs"
        if year is not None:
            self.name = f"{self.iso3}-{year}"  # PyPSA-Earth run name
            self.cutout = self.weather / "cutouts" / f"{self.iso3}-{year}-era5.nc"
            self.year_dir = self.out / str(year)
            self.work = self.out / "workspaces" / str(year)
            self.resources = self.work / "resources" / self.name
            self.networks = self.work / "networks" / self.name

    def for_year(self, year):
        """The same country's paths for another year."""
        return Paths(self.settings, self.iso3, year)

    def stage(self, name):
        """A stage's own folder: result.json, manifest.json and its artifacts."""
        return self.year_dir / "stages" / name

    def stage_network(self, name):
        """The network file a network-editing stage writes (the next stage reads it)."""
        return self.stage(name) / "network.nc"
