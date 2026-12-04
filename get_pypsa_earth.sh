#!/usr/bin/env bash
# Get the PyPSA-Earth the toolkit runs, straight from GitHub, at the commit in pypsa_earth.pin.
#
#   ./get_pypsa_earth.sh [TARGET] [--countries IN,CN,BR] [--no-env] [--no-data]
#
# 1. clones (or fetches) the repository into TARGET and checks out the pinned commit, unmodified;
# 2. installs its pixi environment (pixi.lock), which also runs the toolkit;
# 3. downloads PyPSA-Earth's data bundle (land cover, hydrobasins, GEBCO, EEZ, DemandCast, IRENA, ...)
#    with PyPSA-Earth's own retrieve_databundle_light rule, for the given countries
#    (default: every country with a profile in countries/).
#
# TARGET defaults to $CGD_PYPSA_EARTH, else $CGD_OUT/pypsa-earth, else ~/cgd_runs/pypsa-earth (as cgd).
# Rerunning is safe:
# it never touches local changes (it stops instead) and skips what is already there.
# The data bundle is tens of GB and takes hours to download; run it where it can finish
# undisturbed (e.g. under nohup or in a terminal multiplexer).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
pin_value() { sed -n "s/^$1=//p" "$here/pypsa_earth.pin" | tail -1; }    # read, never execute
PYPSA_EARTH_REPO="$(pin_value PYPSA_EARTH_REPO)"
PYPSA_EARTH_COMMIT="$(pin_value PYPSA_EARTH_COMMIT)"
[[ -n "$PYPSA_EARTH_REPO" && -n "$PYPSA_EARTH_COMMIT" ]] || { echo "pypsa_earth.pin lacks REPO or COMMIT" >&2; exit 1; }

target="${CGD_PYPSA_EARTH:-${CGD_OUT:-$HOME/cgd_runs}/pypsa-earth}"
countries="" env=1 data=1
while (( $# )); do
    case "$1" in
        --countries) countries="$2"; shift 2 ;;
        --no-env) env=0; shift ;;
        --no-data) data=0; shift ;;
        -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
        -*) echo "unknown option $1" >&2; exit 2 ;;
        *) target="$1"; shift ;;
    esac
done

say() { echo "[$(date -u +%FT%TZ)] $*"; }

# 1. the code, unmodified
if [[ -d "$target/.git" ]]; then
    if [[ -n "$(git -C "$target" status --porcelain --untracked-files=no)" ]]; then
        echo "$target has local changes; the toolkit runs an unmodified PyPSA-Earth. Move them away first:" >&2
        git -C "$target" status --short --untracked-files=no >&2
        exit 1
    fi
    if ! git -C "$target" cat-file -e "$PYPSA_EARTH_COMMIT^{commit}" 2>/dev/null; then
        say "fetching $PYPSA_EARTH_REPO"
        git -C "$target" fetch --quiet origin
    fi
else
    say "cloning $PYPSA_EARTH_REPO into $target"
    mkdir -p "$(dirname "$target")"
    git clone --quiet "$PYPSA_EARTH_REPO" "$target"
fi
git -C "$target" -c advice.detachedHead=false checkout --quiet "$PYPSA_EARTH_COMMIT"
say "PyPSA-Earth at $(git -C "$target" describe --tags --always) ($PYPSA_EARTH_COMMIT)"

# 2. the environment
if (( env )); then
    if ! command -v pixi >/dev/null; then
        echo "pixi is not installed; see https://pixi.sh (curl -fsSL https://pixi.sh/install.sh | bash)," \
             "then rerun, or pass --no-env" >&2
        exit 1
    fi
    say "installing the pixi environment (pixi.lock)"
    (cd "$target" && pixi install --frozen)
fi
python="$target/.pixi/envs/default/bin/python"

# 3. the data bundle, by PyPSA-Earth's own rule
if (( data )); then
    if [[ -z "$countries" ]]; then
        countries="$(grep -h '^  iso2:' "$here"/countries/*/profile.yaml 2>/dev/null | awk '{print $2}' | paste -sd, -)"
    fi
    [[ -n "$countries" ]] || { echo "no countries: pass --countries or create profiles first" >&2; exit 1; }
    [[ -x "$python" ]] || { echo "no environment at $python: run without --no-env first" >&2; exit 1; }
    config="$target/config.cgd_databundle.yaml"
    cat > "$config" <<EOF
# written by country_grid_data/get_pypsa_earth.sh: which data bundles to download
countries: [${countries}]
enable: {retrieve_databundle: true, retrieve_databundle_sector: false, retrieve_cost_data: false,
         download_osm_data: false, retrieve_cutout: false, build_cutout: false}
EOF
    say "downloading the data bundle for $countries"
    (cd "$target" && "$python" -m snakemake --cores 1 --configfile "$config" --rerun-incomplete \
        -- retrieve_databundle_light)
fi

if [[ -n "$(git -C "$target" status --porcelain --untracked-files=no)" ]]; then
    echo "warning: PyPSA-Earth's tracked files changed while setting up; cgd will refuse this checkout" >&2
    git -C "$target" status --short --untracked-files=no >&2
    exit 1
fi
say "done. Use it with: export CGD_PYPSA_EARTH=$target"
