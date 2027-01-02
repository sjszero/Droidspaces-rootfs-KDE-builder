# scripts/armada

ArmadaOS-specific adaptations applied on top of the upstream armada package set.
Most files here are copied into the image by `ArmadaOS.Dockerfile`. A few are
build-time or packaging material that travels with the repository instead:
`box64/bench/`, `box64/rpm/`, the `fex/patches/` series (applied by
`build-fex.sh` at build time), `anland/gamescope-port/` and
`pinned-inputs/prism/decky/` (the sources the pinned payload is packed from).

The layout groups files by the subsystem they fix. Keep new files in the
matching directory rather than at the root, and update the `COPY` lines in
`ArmadaOS.Dockerfile` to the grouped path.

## `mangohud/` — overlay metrics

| File | Purpose |
|---|---|
| `mangohud-container-metrics.patch` | Apply on top of upstream: read the kgsl-3d0 temperature reading and add an EAS energy-model CPU power source. |
| `build-mangohud-container.sh` | Fetch a pinned upstream commit, apply that patch, produce a drop-in RPM. |
| `mangohud-energy-model.service` | Bring up the energy-model sysfs entries MangoHud reads at game start. |
| `presets.conf` | Overlay levels 1-4 installed as `/usr/share/mangohud/presets.conf`: level 4 enables `wine` and runs the version row. |
| `mangohud-versions.sh` | The level-4 `exec` row (`/usr/local/bin/armada-mangohud-versions`): box64 build while box64-run runs a game, DXVK/vkd3d-proton stamps while a Wine/Proton game runs. |
| `gamescope-session-mangoapp.patch` | Point the session at the tuned presets file and let gamescope own mangoapp (`--mangoapp`). |

## `box64/` — x86-64 games on the arm64 container

| File | Purpose |
|---|---|
| `build-box64.sh` | Build a pinned upstream box64 and register it through alternatives. The distribution package lacks the dynarec opcode that Godot's .NET runtime emits. |
| `install-x86-64-libs.sh` | Extract the few x86-64 libraries box64 cannot wrap (C++ runtime, ICU, curl chain) from Fedora RPMs into `/usr/lib/box64-x86_64-linux-gnu`. |
| `box64-binfmt` | Mount `binfmt_misc` and register box64 as the x86-64 interpreter, after FEX, so the winner is deterministic. |
| `box64-binfmt.service` | Run that registration at boot; `systemd-binfmt` never starts in a container. |
| `box64-run` | Steam compatibility tool launcher: drops the arm64 library paths Steam injects and sets the .NET knobs the games need. |
| `box64.box64rc` | Installed as `/etc/box64.box64rc`. Global dynarec tuning for this hardware, with the measurement that justifies each value. |
| `bench/bench_fs.c` | Freestanding single-thread x86-64 workload (ALU, memory, SSE, call/return), built `-nostdlib` so only dynarec code is timed. |
| `bench/bench_fs_mt.c` | Freestanding multi-process LOCK-op workload: fork plus a `MAP_SHARED` page, which is the shape of cost strong-memory emulation pays. |
| `bench/run-matrix.sh` | Rebuilds both workloads with the x86-64 cross compiler and prints one setting per row. |
| `compatibilitytool.vdf` | Registers `box64 (Armada)` in Steam's compatibility list for Linux games. |
| `toolmanifest.vdf` | Steam entry point (`/box64-run %verb% --`), deliberately without `require_tool_appid` so the tool runs on the host, not inside the aarch64 Steam Linux Runtime. |

## `anland/` — display backend and session

| File | Purpose |
|---|---|
| `armada-gamescope-startup.sh` | Read the startup FIFO without a deadline when the Anland consumer is absent. |
| `patch-armada-gamescope-startup.py` | Patch the vendor session for Anland startup and optional fullscreen mode. |
| `armada-prism.sh` | `armada-prism %command%` opts one game into ChromaVK TSR and, because ADVK exposes no `VK_CHROMA_prism`, pins that one game to the retained ChromaVK ICD (a user-selected custom ICD is left alone). Start the Android Anland PRISM helper before starting the container so the IPC directory exists. No global injection, no automatic frame generation; ChromaVK and K1 weights are separate prerequisites. Neural super-resolution stays off (`PRISM_NN_SR=0`) because the K1 model lifts shadows across the frame; opt in with `PRISM_NN_SR=1`. |
| `mesa-chromaos/` | Patch series applied on top of the pinned Mesa-Chromaos commit that the Dockerfile builds the ChromaVK/PRISM driver from. The KGSL backend commits are published nowhere else, so they travel with this repository. |
| `armada-steam-anland.sh` | Force Zink and the XRandR preload for the Steam client under Anland. Zink runs on the session stock ICD, which is ADVK once `advk/install.py --select-default` has run and ChromaVK/Turnip before that. |
| `patch-armada-plasma-session.py` | Give the standalone Plasma session an Anland producer environment. |
| `patch-armada-container-desktop-mode.py` | Point Armada Control's desktop-mode read at the container session state. |
| `verify-anland-kwin.py` | Fail the build when KWin lacks the Anland backend. |

## `anland/advk/` — the ADVK Vulkan driver
| File | Purpose |
|---|---|
| `build.sh` | Offline meson/ninja build of the pinned Mesa-Chromaos revision with `-Dvulkan-drivers=advk -Dfreedreno-kmds=kgsl`. Asserts the exact `REVISION`, a clean worktree and `--wrap-mode=nodownload`. |
| `install.py` | Install `libvulkan_advk.so` plus a private `advk`/`chromavk` ICD pair. `--select-default` rewrites the stock `freedreno_icd.aarch64.json` to ADVK; the legacy ChromaVK library, EGL and Gallium are never touched. |
| `armada-vulkan` | `armada-vulkan {advk|chromavk} [--] command` — per-process driver choice, never a global ICD change. |
| `sources.json` | Upstream repository, revision, driver/KMD and `prism_extension: false` (ADVK exposes no `VK_CHROMA_prism`, which is why `armada-prism.sh` falls back to ChromaVK). |
| `submit-smoke.c` | Standalone KGSL submit/readback smoke program used to validate a new ADVK build on the device. |

## `anland/gamescope-port/` — Anland producer for gamescope
| File | Purpose |
|---|---|
| `anland-port.patch` | Overlay applied to the pinned gamescope tree to add the Anland producer path. |
| `apply.py` | Verify `lock.json`'s `base_revision`, apply the overlay and assert the expected patch count. |
| `lock.json` | Pinned base revision and overlay metadata. |
| `test-native-bridge.py` | Offline check of the native bridge contract. |

## `configure/` — first-boot and desktop configuration

| File | Purpose |
|---|---|
| `configure-armada-decky.py` | Configure Decky Loader for the container account and mask the OSTree channel drop-in. |
| `patch-armada-turnip-selection.py` | Scan the configured Decky user's Turnip directory and allow game selections to override the session's stock ICD. |
| `configure-armada-splash.py` | Let the selected container account own the Steam startup splash state. |
| `patch-armada-remove-bazaar-pin.py` | Remove Bazaar from the Plasma taskbar pins. |

## `fex/` — x86-64 via FEX on the arm64 container
| File | Purpose |
|---|---|
| `build-fex.sh` | Build FEX from a pinned commit (`FEX_COMMIT`) with the Android-kernel patches applied at build time (`patch --fuzz=0`). |
| `install-x86-64-libs.sh` | Populate `/usr/lib/fex-emu/rootfs` with the guest glibc/C++ runtime and the multiarch symlink views FEX needs. |
| `install-zink.sh` | Install an x86-64 Mesa stack into the guest RootFS at `/opt/zink` so a guest can run Zink on the host Vulkan driver. |
| `fex-binfmt`, `steam-fex.sh` | Register FEX as the x86-64 interpreter and expose the Steam-facing launcher. |
| `fex-deps.py` | Resolve the guest library list against Fedora x86_64 packages. |
| `patches/` | `0000-armada-android-kernel.patch` plus the per-issue source patches (`sources/`), applied by `build-fex.sh`. |
| `zink-test.c` | Guest GL probe used to validate the Zink stack. |

## `pinned-inputs/` — checksum-pinned runtime payloads
| Directory | Purpose |
|---|---|
| `runtime/` | Base runtime helper modules (`/usr/lib/armada/*`). |
| `control/` | `armada-control` Decky plugin payload. |
| `compat/` | `armada-compat` Decky plugin payload. |
| `prism/` | PRISM Decky plugin + three PRSN models, the FFX Track B shim and the HUD layer. `pack.py` rebuilds `payload.zip` from checksum-pinned RPMs and rewrites the HUD layer manifest to be gated on `ARMADA_CHROMA_HUD=1`; `lock.json` records the archive and per-file SHA256. |

Each directory ships `lock.json` + `payload.zip`; `configure/install-pinned-armada.py` verifies the archive hash and every member before installing.

## `container-setup/` — in-container self-repair
| File | Purpose |
|---|---|
| `armada-container-setup.sh` | CLI that checks/repairs the container (binfmt, box64, FEX, Steam, PRISM mounts) and reports a per-item result code. |
| `armada-container-setup-gui.sh` | GUI front end for the same checks. |
| `armada-container-setup.desktop` | Menu entry. |

The script can sync its own repository at run time from the mirror list (`gh.monlor.com`, `gh-proxy.com`, `github.com`) and falls back to the cached copy.

## `container-state/` — environment snapshot and restore
| File | Purpose |
|---|---|
| `armada-container-state.py` | Create/list/restore bundles of the curated environment (configs, saves, plugin state). Warns when a bundle contains Steam credentials. |
| `armada-container-state-gui.sh`, `.desktop` | Front end and menu entry. |
| `host-transfer.sh` | Android-host side helper (`su -c`) to move bundles between the container rootfs and shared storage. |

## `box64/rpm/` and `box64/patches/`
| File | Purpose |
|---|---|
| `rpm/box64-armada.spec`, `rpm/build-rpm.sh` | Spec and driver that package the pinned box64 build as `box64-armada`; `container-setup` installs that local RPM with `--nogpgcheck` because it is unsigned. |
| `patches/proc-self-maps.patch` | Upstream patch carried for the box64 build. |

## Root — cross-cutting helpers

| File | Purpose |
|---|---|
| `armada-container-session-control` | Container replacement for the base image's `session-control`. |
| `as-user.sh` | Run a command as an unprivileged account, with or without PAM. |
| `port-fex-to-box64.py` | Port the FEX tuning/patch knowledge to box64 presets. |
