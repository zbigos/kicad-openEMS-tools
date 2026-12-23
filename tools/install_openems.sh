#!/usr/bin/env bash
# Build openEMS with the polygon speed-up in patches/, and add what this repo needs to its Python.
#   tools/install_openems.sh [PREFIX]        default: ~/opt/openEMS
# The source is kept in ${SRC:-~/openEMS-Project}. Run it again to patch and rebuild an existing checkout there.
set -euo pipefail
PREFIX="$(realpath -m "${1:-$HOME/opt/openEMS}")"
SRC="${SRC:-$HOME/openEMS-Project}"
VERSION=v0.37.0
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PATCH="$REPO/patches/csxcad-polygon-bounding-box.patch"

if [[ ! -d "$SRC/.git" ]]; then
  git clone https://github.com/thliebig/openEMS-Project.git "$SRC"
  git -C "$SRC" checkout --quiet "$VERSION"
  git -C "$SRC" submodule update --init --recursive
fi
if git -C "$SRC/CSXCAD" apply --reverse --check "$PATCH" 2>/dev/null; then
  echo "patch is already applied"
else
  git -C "$SRC/CSXCAD" apply "$PATCH"
fi

cd "$SRC"
./update_openEMS.sh "$PREFIX" --python --disable-GUI
PY="$PREFIX/venv/bin/python"
"$PY" -m pip install --quiet -e "$REPO[test]"
"$PY" -c "import openEMS, CSXCAD, kicad_openems"
echo
echo "ready. Try:  $PREFIX/venv/bin/kicad-openems run $REPO/examples/three_traces/config.yaml"
