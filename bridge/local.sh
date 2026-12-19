#!/bin/sh
# Restrict the private library and plugin paths to this command and its children.
set -eu
prefix="$HOME/.local/flow8-audio"
test -x "$prefix/bin/pipewire" || { echo "Run build-local.sh first" >&2; exit 1; }
export PATH="$prefix/bin:$PATH"
export LD_LIBRARY_PATH="$prefix/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PIPEWIRE_MODULE_DIR="$prefix/lib/pipewire-0.3"
export SPA_PLUGIN_DIR="$prefix/lib/spa-0.2"
exec "$@"
