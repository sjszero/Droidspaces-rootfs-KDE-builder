"""Keep the ChromaVK/PRISM driver and its pinned inputs in one piece.

The driver is compiled inside the image from one pinned upstream commit plus a
patch series that exists only in this repository. The PRISM assets -- three PRSN
models, the FFX bridge and the Chroma HUD -- come from three checksum-pinned
RPMs, and the Decky plugin that manages them is built from this repository; the
installer ships both as a single offline bundle. These checks keep the pin, the
patch series, the meson options that were validated on the device, and the
install order in sync.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "ArmadaOS.Dockerfile"
PATCHES = ROOT / "scripts/armada/anland/mesa-chromaos"
BUNDLE = ROOT / "scripts/armada/pinned-inputs/prism"
LAUNCHER = ROOT / "scripts/armada/anland/armada-prism.sh"

MESA_COMMIT = "add82fda88f328adf9a7e37efa224f2d49978b39"
# The launcher still falls back to the K1 model when no profile is saved.
MODEL = "usr/share/chromaos/prism/prism_k1_flash_fp16.bin"
MODELS = (
    MODEL,
    "usr/share/chromaos/prism/prism_dlss5_multi_400k_fp16.bin",
    "usr/share/chromaos/prism/prism_dlss5_multi_1m_fp16.bin",
)
PLUGIN = "usr/share/decky-plugins/armada-prism"
RPM_REPOSITORY = "https://repo.code002.xyz/rpm/45/aarch64/"
# 4 commits: 29 files modified and 5 added, measured against the pinned commit.
MODIFIED_FILES = 29
ADDED_FILES = 5


def load_installer():
    spec = importlib.util.spec_from_file_location(
        "pinned_inputs", ROOT / "scripts/armada/configure/install-pinned-armada.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ChromaVkBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        cls.patches = sorted(PATCHES.glob("[0-9][0-9][0-9][0-9]-*.patch"))

    def test_upstream_commit_is_pinned(self):
        self.assertIn(f"ARG MESA_CHROMAOS_COMMIT={MESA_COMMIT}", self.dockerfile)
        self.assertIn("ARG MESA_CHROMAOS_REPOSITORY=https://github.com/Project-ChromaOS/Mesa-Chromaos.git",
                      self.dockerfile)
        # A moving branch would defeat the pin.
        self.assertNotRegex(self.dockerfile, r"ARG MESA_CHROMAOS_(BRANCH|TAG)=")

    def test_patch_series_is_complete(self):
        self.assertEqual([p.name[:4] for p in self.patches], ["0001", "0002", "0003", "0004"])
        added = 0
        touched = set()
        for patch in self.patches:
            text = patch.read_text(encoding="utf-8")
            self.assertIn("diff --git ", text, patch.name)
            added += text.count("\nnew file mode ")
            touched.update(re.findall(r"^diff --git a/(\S+) b/\S+$", text, re.M))
        self.assertEqual(added, ADDED_FILES)
        # The KGSL backend files are the reason the series exists at all.
        for name in ("kgsl_bo.c", "kgsl_device.c", "kgsl_pipe.c", "kgsl_priv.h",
                     "kgsl_ringbuffer_sp.c"):
            self.assertIn(f"src/freedreno/drm/kgsl/{name}", touched)
        self.assertIn("src/freedreno/vulkan/tu_knl_kgsl.cc", touched)
        self.assertIn("meson.build", touched)

    def test_dockerfile_asserts_the_patch_series_landed(self):
        for needle in ('= 4', f"= {MODIFIED_FILES}", f"= {MODIFIED_FILES + ADDED_FILES}"):
            self.assertIn(needle, self.dockerfile)
        self.assertIn("git -C \"$SRC\" apply --check", self.dockerfile)
        self.assertIn("test \"$(git -C \"$SRC\" rev-parse HEAD)\" = \"$MESA_CHROMAOS_COMMIT\"",
                      self.dockerfile)

    def test_meson_options_match_the_validated_build(self):
        # The deployed driver was configured exactly like this on the device;
        # debug=false/b_ndebug=true are load-bearing, not cosmetic.
        options = (
            "--prefix=/usr/local",
            "--libdir=lib64",
            "--buildtype=debugoptimized",
            "-Ddebug=false",
            "-Db_ndebug=true",
            "-Dgallium-drivers=freedreno,llvmpipe,zink",
            "-Dvulkan-drivers=freedreno,swrast",
            "-Dfreedreno-kmds=kgsl,msm",
            "-Dplatforms=x11,wayland",
            "-Dglx=dri",
            "-Degl=enabled",
            "-Dllvm=enabled",
            "-Dbuild-tests=false",
            "-Dgallium-rusticl=false",
        )
        for option in options:
            self.assertIn(option, self.dockerfile)

    def test_driver_installs_after_install_mesa(self):
        # install-mesa unpacks a Turnip archive over the same files, so the
        # ChromaVK block has to come after it or the driver is overwritten.
        mesa = self.dockerfile.index("/usr/local/sbin/install-mesa --1")
        chromavk = self.dockerfile.index("MESA_CHROMAOS_COMMIT")
        self.assertLess(mesa, chromavk)
        # The toolchain is rolled back so it never reaches the image.
        self.assertIn('dnf -y history undo "$TOOLCHAIN_TX"', self.dockerfile)

    def test_switch_is_gated_on_mesa_and_anland(self):
        self.assertIn("ARG CHROMAVK_ARG=true", self.dockerfile)
        self.assertIn('if [ "$ENABLE_mesa_ARG" != "true" ] || [ "$DISPLAY_BACKEND" != "anland-wayland" ]',
                      self.dockerfile)
        self.assertIn('[ "$CHROMAVK_ARG" != "true" ]', self.dockerfile)

    def test_installed_files_are_verified(self):
        # A driver without the PRISM layer is plain Turnip: fail the build.
        self.assertIn("grep -aq 'VK_CHROMA_prism' /usr/lib64/libvulkan_freedreno.so",
                      self.dockerfile)
        # The stock ICD entry keeps its name, so it is rewritten to match.
        self.assertIn('icd["ICD"]["library_path"] = "/usr/lib64/libvulkan_freedreno.so"',
                      self.dockerfile)
        # libgbm stays stock: that is the combination validated on the device.
        self.assertNotIn("/usr/lib64/libgbm.so", self.dockerfile)

    def test_prism_bundle_installs_the_pinned_assets(self):
        installer = load_installer()
        manifest, files = installer.read_bundle(BUNDLE)
        # 14 system assets plus the 7 files of the Decky plugin.
        self.assertEqual(len(files), 21)
        self.assertEqual(manifest["replaceDirectories"], [PLUGIN])
        self.assertTrue(installer.PRISM_FILES.issubset(files))
        for model in MODELS:
            self.assertEqual(manifest["files"][model]["mode"], 0o644)
            self.assertEqual(
                hashlib.sha256(files[model]).hexdigest(),
                manifest["files"][model]["sha256"])
            # The destination must be one the installer is allowed to write.
            self.assertEqual(str(installer.safe_path(model)), model)
        self.assertEqual(manifest["files"][PLUGIN + "/launch"]["mode"], 0o755)
        # Anything the upstream packages ship for the daemon stays out: no
        # V79 prismd, no sudoers rule, no arbitrary lib64 payload.
        for name in ("usr/bin/prismd", "etc/sudoers.d/chromaos-hud",
                     "usr/lib64/libVkLayer_chroma_hud.so"):
            self.assertNotIn(name, files)
            with self.assertRaises(ValueError):
                installer.safe_path(name)

    def test_launcher_probes_the_bundled_model(self):
        text = LAUNCHER.read_text(encoding="utf-8")
        # Without a saved Decky profile the launcher keeps its K1 default.
        self.assertIn(f"/{MODEL}", text)
        # A profile selects one of the three pinned models by bare filename.
        self.assertIn("model=/usr/share/chromaos/prism/$weights", text)
        # Neural super-resolution lifts shadows across the frame, which reads as
        # a glow: it stays opt-in.
        self.assertIn("PRISM_NN_SR=${PRISM_NN_SR:-0}", text)
        self.assertNotIn("PRISM_NN_SR=${PRISM_NN_SR:-1}", text)

    def test_dockerfile_installs_the_bundle(self):
        # Only the packed payload crosses into the build: the plugin sources and
        # node_modules must never be part of the image build context.
        self.assertIn(
            "COPY scripts/armada/pinned-inputs/prism/lock.json "
            "scripts/armada/pinned-inputs/prism/payload.zip /tmp/armada-pinned-prism/",
            self.dockerfile)
        self.assertNotIn("COPY scripts/armada/pinned-inputs/prism /tmp/armada-pinned-prism/",
                         self.dockerfile)
        self.assertIn(
            "python3 /usr/libexec/armada/install-pinned-inputs --bundle /tmp/armada-pinned-prism",
            self.dockerfile)
        for model in MODELS:
            self.assertIn(f"test -s /{model}", self.dockerfile)
        self.assertIn('test -x "$plugin/launch"', self.dockerfile)
        self.assertIn('test -s "$plugin/dist/index.js"', self.dockerfile)
        self.assertIn('PYTHONPATH="$plugin/py_modules:$plugin" python3 -B -c', self.dockerfile)

    def test_lock_file_is_well_formed(self):
        manifest = json.loads((BUNDLE / "lock.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(manifest["name"], "prism")
        self.assertEqual(manifest["archive"], "payload.zip")
        self.assertEqual(
            manifest["archiveSha256"],
            hashlib.sha256((BUNDLE / "payload.zip").read_bytes()).hexdigest())
        self.assertEqual(manifest["provenance"]["repository"], RPM_REPOSITORY)
        self.assertEqual(len(manifest["provenance"]["rpmSha256"]), 3)
        for digest in manifest["provenance"]["rpmSha256"].values():
            self.assertEqual(len(digest), 64)
        self.assertEqual(
            manifest["files"][MODEL]["sha256"],
            "3bc7f22e1b2eb3539be55059774e9da672ea49fade41e42841bb000dee61d666")


if __name__ == "__main__":
    unittest.main()