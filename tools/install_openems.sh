#!/usr/bin/env bash
# Build openEMS, and add what this repo needs to its Python.
#   tools/install_openems.sh [PREFIX]        default: ~/opt/openEMS
# Set JOBS to the number of cores you have in a container: it may see all cores of the host, and compile until memory is full.
# The source is kept in ${SRC:-~/openEMS-Project}. An existing checkout there is used as it is.
set -euo pipefail
PREFIX="$(realpath -m "${1:-$HOME/opt/openEMS}")"
SRC="${SRC:-$HOME/openEMS-Project}"
VERSION=v0.37.0
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ ! -d "$SRC/.git" ]]; then
  git clone https://github.com/thliebig/openEMS-Project.git "$SRC"
  git -C "$SRC" checkout --quiet "$VERSION"
  git -C "$SRC" submodule update --init --recursive
fi

cd "$SRC"
./update_openEMS.sh "$PREFIX" --python --disable-GUI --njobs "${JOBS:-$(nproc)}"
PY="$PREFIX/venv/bin/python"
"$PY" -m pip install --quiet -e "$REPO[test]"
"$PY" -c "import openEMS, CSXCAD, kicad_openems"
echo
echo "ready. Try:  $PREFIX/venv/bin/kicad-openems run $REPO/examples/three_traces/config.yaml"
