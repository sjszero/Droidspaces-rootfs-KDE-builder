#!/usr/bin/env bash
# Offline build/staging only. Prepare native dependencies and four Rust wraps first.
# No live installation, session restart, or source modification.
set -euo pipefail
: "${SOURCE_DIR:?set SOURCE_DIR to the pinned Mesa checkout}"
: "${BUILD_DIR:?set BUILD_DIR outside the source checkout}"
: "${DESTDIR:?set DESTDIR to a private stage directory}"
JOBS=${JOBS:-4}
[[ $JOBS =~ ^[1-9][0-9]*$ ]] || { echo 'Invalid JOBS' >&2; exit 1; }
REVISION=8f1acdc23e1966f646c709c099e3dbe8a2620e06
[[ $(git -C "$SOURCE_DIR" rev-parse HEAD) == "$REVISION" ]] || { echo 'Unexpected ADVK source revision' >&2; exit 1; }
git -C "$SOURCE_DIR" diff --exit-code --quiet
git -C "$SOURCE_DIR" diff --cached --exit-code --quiet
setup_args=()
[[ ! -f $BUILD_DIR/meson-private/coredata.dat ]] || setup_args+=(--reconfigure)
meson setup "${setup_args[@]}" "$BUILD_DIR" "$SOURCE_DIR" --prefix=/usr --libdir=lib64 \
    --buildtype=release --wrap-mode=nodownload \
    -Dvulkan-drivers=advk -Dgallium-drivers= -Dfreedreno-kmds=kgsl \
    -Dplatforms=x11,wayland -Dglx=disabled -Degl=disabled -Dgbm=disabled \
    -Dopengl=false -Dgles1=disabled -Dgles2=disabled -Dllvm=disabled \
    -Dvideo-codecs= -Dbuild-tests=false
ninja -C "$BUILD_DIR" -j"$JOBS"
DESTDIR="$DESTDIR" meson install -C "$BUILD_DIR" --no-rebuild
test -s "$DESTDIR/usr/lib64/libvulkan_advk.so"
test -s "$DESTDIR/usr/share/vulkan/icd.d/advk_icd.aarch64.json"
printf 'ADVK_BUILD_OK revision=%s stage=%s\n' "$REVISION" "$DESTDIR"
