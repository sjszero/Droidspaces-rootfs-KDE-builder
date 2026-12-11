# Pinned Armada runtime and Decky inputs

These three bundles are intentional image build inputs. Runtime and Control retain
the revisions tested in the Droidspaces container. Compat now pins the ds v0.0.2
release, replacing the earlier development payload. No node_modules, caches, test
output, user settings or Steam data are included.

| Bundle | Files | Source |
| --- | ---: | --- |
| runtime | 10 | Freedom system_files at the commit recorded in runtime/lock.json |
| control | 44 | Control v2 at the submodule commit recorded in control/lock.json |
| compat | 32 | Compat ds v0.0.2 release at the commit recorded in compat/lock.json |

Each lock.json records the source revision, build/provenance information, payload
ZIP SHA256, every installed path, file SHA256 and mode. Compat additionally records
the original release ZIP name, SHA256, version and droidspaces target. Its payload
contains every release member, including build-manifest.json, with only the common
armada-compat/ prefix replaced by usr/share/decky-plugins/armada-compat/.

Runtime also pins armada-decky-sync from the same immutable Freedom revision.
Its single-bundle seed path works without bootc/rpm-ostree; newer OS-channel
selection defers fresh Loader installation in a Droidspaces container. The Decky
account adapter masks the vendor 50-armada-decky-channel.conf drop-in so its
armada-specific read-only path and channel pre-start do not affect this image.

Control is captured before the box64 adapter. Runtime and Control are installed
before port-fex-to-box64.py. Compat is installed after the expensive native builds
to preserve their cache; the Dockerfile asserts its release version and target.
Later container patches select the session account and initialize Slay the Spire
2's conservative profile.

The ZIPs use sorted file names, a fixed 1980-01-01 timestamp, regular-file modes,
DEFLATE compression and no directory entries. install-pinned-armada.py validates
the entire archive and every destination before installation. Plugin directories
are replaced so removed upstream modules cannot remain in a newer image.

To update, build and test the selected immutable revisions first (Control: npm ci
then npm run build; Compat ds: npm ci then npm run check). Verify the release ZIP
with scripts/verify_package.py and SHA256SUMS; native ArmadaOS ZIPs are not suitable
for this image. Collect runtime from Freedom's system_files, Control from its
build tree and Compat from the verified release ZIP. Preserve destination paths
and deterministic ZIP rules, update provenance plus archive/per-file hashes, then
run the builder tests and replay the adapters in an isolated root. Do not pin a
local path or a moving branch.

Offline checks can run directly with:

```sh
python3 -m unittest discover -s tests -v
python3 scripts/armada/configure/install-pinned-armada.py --bundle scripts/armada/pinned-inputs/runtime --root /path/to/isolated-root
```

The v0.0.2 release passed software gates on both branches. Its builder pin is
verified through isolated installation; the formal ZIP was not redeployed to the
live container during release preparation. Earlier game/UI evidence belongs to
the development payload. File replay does not verify a complete RootFS build,
first-boot systemd ordering or an image deployment.
