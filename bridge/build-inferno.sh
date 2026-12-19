#!/bin/sh
# Reproducible, user-local build. Requires cargo, rustc, git, pkg-config, ALSA development files.
set -eu
work="${1:-$HOME/flow8-build/inferno}"
prefix="$HOME/.local/flow8-inferno"
mkdir -p "$work" "$prefix/lib" "$prefix/bin"
cd "$work"
export CARGO_TARGET_DIR="$PWD/target"
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-2}"
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2
export CARGO_NET_GIT_FETCH_WITH_CLI=true
pkg-config --exists alsa
checkout(){
    if [ ! -d "$1/.git" ]; then
        git clone --no-checkout "$2" "$1"
        git -C "$1" checkout --detach "$3"
    fi
    test "$(git -C "$1" rev-parse HEAD)" = "$3" || { echo "Unexpected revision in $1" >&2; exit 1; }
    git -C "$1" submodule update --init --recursive
}
checkout src https://github.com/teodly/inferno.git 9767558e0905c9e9c960f5a60e050fbdc38300b7
checkout statime https://github.com/teodly/statime.git 244f20a56c173b1881f2e5e83652bb8b8209b2ab
(cd src && cargo build --release --locked -p alsa_pcm_inferno)
(cd statime && cargo build --release --locked -p statime-linux --bin statime)
install -m 0755 target/release/libasound_module_pcm_inferno.so "$prefix/lib/"
install -m 0755 target/release/statime "$prefix/bin/"
echo "Inferno installed for this user only. Run sh bridge/check-inferno.sh from the project."
