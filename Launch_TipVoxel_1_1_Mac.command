#!/bin/zsh
# TipVoxel 1.1 macOS launcher. Place beside TipVoxel_1_1.py.
# Uses a local venv, a named Conda environment, or a Python on PATH.
# It does not modify the installation or the scientific HDF5 data.
cd -- "$(dirname -- "$0")" || exit 1

PYTHON=""
for candidate in \
  "./.venv/bin/python" \
  "$HOME/miniforge3/envs/tipvoxel/bin/python" \
  "$HOME/miniconda3/envs/tipvoxel/bin/python" \
  "$HOME/anaconda3/envs/tipvoxel/bin/python" \
  "$HOME/opt/miniconda3/envs/tipvoxel/bin/python"; do
    if [[ -x "$candidate" ]]; then
        PYTHON="$candidate"
        break
    fi
done

if [[ -z "$PYTHON" ]]; then
    if command -v python3 >/dev/null 2>&1; then
        PYTHON="$(command -v python3)"
    else
        print -r -- "No Python 3 installation found. See README.md for macOS setup."
        read -r '?Press Return to close this window...'
        exit 1
    fi
fi

"$PYTHON" TipVoxel_1_1.py
status=$?
if (( status != 0 )); then
    print -r -- "TipVoxel did not start (exit status $status)."
    print -r -- "Python used: $PYTHON"
    print -r -- "See README.md; install dependencies for this Python environment."
    read -r '?Press Return to close this window...'
fi
exit $status
