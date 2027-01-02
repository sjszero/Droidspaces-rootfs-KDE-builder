#!/usr/bin/bash
# Steam launch option: armada-prism %command% (never wrap gamescope itself).
if (( $# == 0 )); then
    printf 'Usage: armada-prism command [args...]\n' >&2
    exit 64
fi

# Decky's launch chain is opt-in. With no saved profile, a manual
# `armada-prism %command%` still enables the original in-place preset.
auto=${ARMADA_PRISM_AUTO:-0}
unset ARMADA_PRISM_AUTO
helper=/usr/share/decky-plugins/armada-prism/py_modules/armada_prism.py
target=unset
weights=-
if [[ -r $HOME/.config/armada/prism.json && -r $helper ]]; then
    read -r target weights sharp gpu_only < <(/usr/bin/python3 -IB "$helper") || target=unset
fi
if [[ $target == disabled || ( $target == unset && $auto == 1 ) ]]; then
    exec "$@"
fi
# ADVK has no VK_CHROMA_prism. An explicit PRISM launch selects the retained
# ChromaVK ICD, but never overrides a separately selected per-game custom ICD.
# ARMADA_VULKAN_ROOT is a test-only path prefix; the shipped default is empty
# and keeps the absolute paths below unchanged.
vulkan_root=${ARMADA_VULKAN_ROOT:-}
legacy_icd=$vulkan_root/usr/share/armada/vulkan/chromavk_icd.aarch64.json
stock_icd=$vulkan_root/usr/share/vulkan/icd.d/freedreno_icd.aarch64.json
advk_icd=$vulkan_root/usr/share/armada/vulkan/advk_icd.aarch64.json
custom_driver=0
for key in VK_DRIVER_FILES VK_ICD_FILENAMES; do
    value=${!key:-}
    if [[ -n $value && $value != "$stock_icd" && $value != "$advk_icd" ]]; then
        custom_driver=1
    fi
done
if [[ $custom_driver == 0 && -r $legacy_icd ]]; then
    export VK_DRIVER_FILES=$legacy_icd VK_ICD_FILENAMES=$legacy_icd
fi
if [[ $target != unset ]]; then
    export CHROMAPRISM=${CHROMAPRISM:-$target} CHROMAPRISM_SHARP=${CHROMAPRISM_SHARP:-$sharp}
    if [[ $gpu_only == 1 ]]; then
        export PRISM_NPU=${PRISM_NPU:-0}
    fi
fi

# Keep an explicit override. A missing daemon is not a game startup error.
if [[ -z ${PRISMD_SOCKET:-} ]]; then
    if [[ -S /run/prismd.sock && ! -S /run/anland-prism/prismd.sock ]]; then
        PRISMD_SOCKET=/run/prismd.sock
    else
        PRISMD_SOCKET=/run/anland-prism/prismd.sock
    fi
fi
export PRISMD_SOCKET
# Only this game may load the optional Chroma HUD collector.
export ARMADA_CHROMA_HUD=${ARMADA_CHROMA_HUD:-1}
if [[ -z ${PRISM_NPU:-} ]]; then
    if [[ -S $PRISMD_SOCKET ]]; then
        PRISM_NPU=1
    else
        PRISM_NPU=0
    fi
fi
export PRISM_NPU
export CHROMAPRISM=${CHROMAPRISM:-inplace}
# Keep legacy K1 opt-in while using the real filenames from the RPM.
model=/usr/share/chromaos/prism/prism_k1_flash_fp16.bin
if [[ $weights != - ]]; then
    model=/usr/share/chromaos/prism/$weights
fi
model=${PRISM_SR_MODEL:-$model}
if [[ -f $model && -r $model ]]; then
    export PRISM_SR_MODEL=$model
    if [[ $weights != - && -z ${PRISM_NN_SR:-} ]]; then
        PRISM_NN_SR=1
    fi
    export PRISM_NN_SR=${PRISM_NN_SR:-0}
fi
exec "$@"
