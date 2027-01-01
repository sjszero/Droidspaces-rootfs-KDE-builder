"""Exercise real package-command construction without touching the host RPM DB."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/install-fcitx5.sh"
NEVRA = "qt6-qtbase-6.11.3-1.fc44.aarch64"
FAKE_TOOL = r'''
import json, os
from pathlib import Path
import sys
name = Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["CALL_LOG"], "a") as log:
    log.write(json.dumps([name, *args]) + "\n")
if name == "rpm":
    if "--qf" in args:
        if os.environ.get("NO_QT") == "1":
            sys.exit(1)
        print("qt6-qtbase-6.11.3-1.fc44.aarch64", end="")
    elif os.environ.get("OPTIONAL_MISSING") == "1":
        sys.exit(1)
elif "--skip-broken" in args:
    sys.exit(int(os.environ.get("OPTIONAL_RC", "0")))
else:
    sys.exit(int(os.environ.get("BASE_RC", "0")))
'''


class FcitxInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fcitx-test-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.rootfs = self.base / "rootfs"
        (self.rootfs / "etc").mkdir(parents=True)
        self.log = self.base / "calls.jsonl"
        for name in ("dnf", "rpm", "apt-get", "pacman"):
            path = self.bin / name
            path.write_text(f"#!{sys.executable}\n" + FAKE_TOOL)
            path.chmod(0o755)

    def install(self, distro="fedora", backend="anland-wayland", chinese="true", **extra):
        (self.rootfs / "etc/os-release").write_text(f"ID={distro}\n")
        env = {**os.environ, "PATH": f"{self.bin}:/usr/bin:/bin",
               "ROOTFS_DIR": str(self.rootfs), "DISPLAY_BACKEND": backend,
               "CALL_LOG": str(self.log), **extra}
        return subprocess.run(["/bin/sh", str(SCRIPT), "install", chinese], env=env,
                              capture_output=True, text=True, timeout=8)

    def calls(self, name):
        return [c for c in map(json.loads, self.log.read_text().splitlines()) if c[0] == name]

    def test_wayland_locks_installed_qt_and_splits_optional_packages(self):
        p = self.install()
        self.assertEqual(p.returncode, 0, p.stderr)
        base, optional = self.calls("dnf")
        self.assertNotIn("fcitx5-qt6", base)
        self.assertNotIn("fcitx5-configtool", base)
        self.assertIn("fcitx5-chinese-addons", base)
        self.assertIn(NEVRA, optional)
        self.assertIn("--best", optional)
        self.assertIn("--skip-broken", optional)
        self.assertIn("fcitx5-qt6", optional)
        self.assertNotIn("--allowerasing", optional)

    def test_skipped_optional_packages_warn_without_failing_base(self):
        p = self.install(OPTIONAL_MISSING="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("warning: skipped fcitx5-qt6", p.stderr)
        self.assertIn("warning: skipped fcitx5-configtool", p.stderr)
        self.assertEqual(len(self.calls("dnf")), 2)

    def test_missing_qt_has_no_empty_or_fabricated_pin(self):
        p = self.install(chinese="false", NO_QT="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        base, optional = self.calls("dnf")
        self.assertNotIn("fcitx5-chinese-addons", base)
        self.assertNotIn("", optional)
        self.assertNotIn(NEVRA, optional)

    def test_x11_keeps_strict_single_transaction(self):
        p = self.install(backend="x11")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(self.calls("dnf")), 1)
        self.assertIn("fcitx5-qt6", self.calls("dnf")[0])
        self.assertIn("fcitx5-configtool", self.calls("dnf")[0])
        self.assertNotIn("--skip-broken", self.calls("dnf")[0])
        self.assertEqual(self.calls("rpm"), [])

    def test_base_transaction_failure_stops_optional_install(self):
        p = self.install(BASE_RC="42")
        self.assertEqual(p.returncode, 42, p.stderr)
        self.assertEqual(len(self.calls("dnf")), 1)
        self.assertEqual(self.calls("rpm"), [])

    def test_optional_repository_error_is_not_silenced(self):
        p = self.install(OPTIONAL_RC="9")
        self.assertEqual(p.returncode, 9, p.stderr)
        self.assertNotIn("warning: skipped", p.stderr)

    def test_debian_keeps_its_original_frontends(self):
        p = self.install(distro="debian")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("fcitx5-frontend-qt6", self.calls("apt-get")[0])
        self.assertEqual(self.calls("dnf"), [])

    def test_arch_keeps_its_original_group(self):
        p = self.install(distro="arch", chinese="false")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("fcitx5-im", self.calls("pacman")[0])
        self.assertEqual(self.calls("dnf"), [])


if __name__ == "__main__":
    unittest.main()