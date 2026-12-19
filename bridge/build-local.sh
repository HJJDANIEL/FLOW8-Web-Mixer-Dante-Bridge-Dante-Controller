#!/bin/sh
# Use two local, unpacked release trees, no network or system installation.
set -eu
if [ "$#" -ne 2 ] || [ "$(id -u)" -eq 0 ]; then
    echo "Usage (normal user): sh build-local.sh /src/pipewire-1.6.x /src/linuxptp-4.4" >&2
    exit 2
fi
pw=$(realpath "$1")
ptp=$(realpath "$2")
prefix="$HOME/.local/flow8-audio"
build="$pw/build-flow8"
if [ ! -f "$pw/meson.build" ] || [ ! -f "$ptp/ptp4l.c" ]; then
    echo "Source files not found" >&2
    exit 2
fi
pkg-config --print-errors --exists 'alsa >= 1.2.6' sndfile dbus-1
meson setup "$build" "$pw" --prefix="$prefix" --libdir=lib --buildtype=release \
    --wrap-mode=nodownload -Dauto_features=disabled -Dalsa=enabled \
    -Dpw-cat=enabled -Dsndfile=enabled -Ddbus=enabled -Dflatpak=disabled \
    -Dpipewire-jack=disabled -Dpipewire-v4l2=disabled -Dsession-managers=[] \
    -Dtests=disabled -Dexamples=disabled -Drlimits-install=false \
    -Dudevrulesdir="$prefix/lib/udev/rules.d"
meson compile -C "$build" -j 2
meson install -C "$build" --no-rebuild
make -C "$ptp" -j 2 ptp4l pmc
install -m 755 "$ptp/ptp4l" "$ptp/pmc" "$prefix/bin/"
test -r "$prefix/lib/pipewire-0.3/libpipewire-module-rtp-sink.so"
test -r "$prefix/lib/pipewire-0.3/libpipewire-module-rtp-sap.so"
test -r "$prefix/lib/spa-0.2/alsa/libspa-alsa.so"
LD_LIBRARY_PATH="$prefix/lib" "$prefix/bin/pipewire" --version
"$prefix/bin/ptp4l" -v
echo "Installed locally in $prefix. No audio or time service was started."
