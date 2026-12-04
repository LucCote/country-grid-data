"""Small helpers shared by every module: time stamps, hashing, atomic JSON, locks, files."""

import fcntl
import json
import os
import shutil
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path


def stamp():
    """The current UTC time, to the second, as ISO 8601."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(path):
    """SHA-256 of a file (read in 1 MB blocks, so large networks do not fill memory)."""
    h = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def digest_text(text):
    """SHA-256 of a text."""
    return sha256(text.encode()).hexdigest()


def save_json(path, value):
    """Write JSON atomically: a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, default=str) + "\n")
    tmp.replace(path)


def load_json(path, default=None):
    """Parsed JSON from a file, or `default` if it does not exist."""
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def locked(path):
    """An exclusive lock file, so two processes never work on the same country-year stage."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise SystemExit(f"Another process holds {path}") from None
    return handle


def copy_missing(source, target):
    """Copy a file or folder, never overwriting what is already there."""
    source, target = Path(source), Path(target)
    if source.is_dir():
        for item in source.iterdir():
            if item.name not in {"__pycache__", ".git", ".snakemake"}:
                copy_missing(item, target / item.name)
    elif not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def link_missing(source, target):
    """Symlink target -> source unless target already exists."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() and not target.is_symlink():
        target.symlink_to(Path(source).resolve())


def write_if_changed(path, text):
    """Write text only if it differs, so file times (and Snakemake) see no change otherwise."""
    path = Path(path)
    if path.exists() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def parse_years(text):
    """'2020-2025' or '2020,2022' -> [2020, ...]."""
    years = []
    for part in str(text).split(","):
        first, _, last = part.strip().partition("-")
        years += range(int(first), int(last or first) + 1)
    return years


def hours_of(year):
    """Every hour of a calendar year (naive UTC timestamps)."""
    import pandas as pd

    return pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", inclusive="left", freq="h")


def haversine_km(lon1, lat1, lon2, lat2):
    """Great-circle distance in km; any argument may be an array."""
    import numpy as np

    lon1, lat1, lon2, lat2 = map(np.radians, [lon1, lat1, lon2, lat2])
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * np.arcsin(np.sqrt(a))


def rounded(value, digits=3):
    """Round floats inside nested dicts/lists, for compact summaries."""
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, dict):
        return {k: rounded(v, digits) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [rounded(v, digits) for v in value]
    return value


def keep_raw(target, record_path, raw_name):
    """Keep a tool's original output beside a file the toolkit edits in place.

    `target` is a fresh output (copied to raw) unless it still has the hash recorded the
    last time the toolkit wrote it. Edits are always rebuilt from raw, so reruns never
    compound (e.g. scale twice).
    """
    target = Path(target)
    raw = target.with_name(raw_name)
    if not raw.exists() or load_json(record_path, {}).get("output_sha256") != digest(target):
        shutil.copy2(target, raw)
    return raw


def replace_if_changed(new, target):
    """Move `new` over `target` only if the bytes differ (keeps target's time stamp otherwise)."""
    new, target = Path(new), Path(target)
    if target.exists() and digest(new) == digest(target):
        new.unlink()
        return False
    new.replace(target)
    return True


def physical_memory_gb():
    """This machine's RAM in GB (inf if unknown)."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (ValueError, OSError, AttributeError):
        return float("inf")


def mem_gb(text):
    """'48G' / '48000M' / '1T' -> GB."""
    text = str(text).strip().upper()
    unit = {"K": 1e-6, "M": 1e-3, "G": 1.0, "T": 1e3}.get(text[-1], 1e-3)
    return float(text.rstrip("KMGT")) * unit


def compute_budget(profile, kind):
    """(cores, memory GB, hours) a stage may use: the profile's budget, capped by this machine."""
    res = profile.resources(kind)
    cores = max(1, min(int(res["cpus"]), os.cpu_count() or 1))
    return cores, min(mem_gb(res["mem"]), physical_memory_gb()), hours_in(res["time"])


def hours_in(wall):
    """A duration ('D-HH:MM:SS' or 'HH:MM:SS') in hours."""
    days, _, clock = str(wall).rpartition("-")
    h, m, s = (list(map(int, clock.split(":"))) + [0, 0])[:3]
    return int(days or 0) * 24 + h + m / 60 + s / 3600
