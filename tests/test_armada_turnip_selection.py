"""Regression coverage for user Turnip discovery and driver override precedence."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/armada/configure/patch-armada-turnip-selection.py'
SPEC = importlib.util.spec_from_file_location('turnip_selection_patch', SCRIPT)
PATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PATCH)

HOME_SOURCE = '''import os
from pathlib import Path
USER_HOME = Path("/var/home/armada")
def turnip_drivers():
    return armada_turnip.list_drivers(USER_HOME)
'''
# The existing launcher function, including its missing-driver fallback.
LAUNCH_SOURCE = '''import os
VK_DRIVER_ENV = ("VK_DRIVER_FILES", "VK_ICD_FILENAMES")
def apply_turnip(settings):
    driver = settings.get("turnipDriver")
    if not isinstance(driver, str) or driver in ("", armada_turnip.STABLE):
        return
    if any(key in os.environ for key in VK_DRIVER_ENV):
        return
    manifests = turnip_manifests(driver)
    if not manifests or any(os.pathsep in manifest for manifest in manifests):
        print(f"no Turnip driver {driver!r}, using the default")
        return
    for key in VK_DRIVER_ENV:
        os.environ[key] = os.pathsep.join(manifests)
'''
STOCK = '/usr/share/vulkan/icd.d/freedreno_icd.aarch64.json'
CUSTOM = '/cache/armada-turnip/droiddeck-turnip.json'


class TurnipPatch(unittest.TestCase):
    def setUp(self):
        cache = Path.home() / '.cache/armada-turnip-tests'
        cache.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / 'tweaks.py'
        self.launch = self.root / 'launcher'
        self.home.write_text(HOME_SOURCE)
        self.launch.write_text(LAUNCH_SOURCE)

    def apply(self):
        with contextlib.redirect_stdout(io.StringIO()):
            PATCH.patch(self.home, self.launch)

    def test_idempotent_without_touching_modes_or_mtime(self):
        self.launch.chmod(0o755)
        self.apply()
        before = [(p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_mode)
                  for p in (self.home, self.launch)]
        self.apply()
        self.assertEqual(before, [(p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_mode)
                                  for p in (self.home, self.launch)])

    def test_missing_launcher_anchor_keeps_both_originals(self):
        self.launch.write_text('def upstream_changed():\n    pass\n')
        before = [p.read_bytes() for p in (self.home, self.launch)]
        with self.assertRaisesRegex(ValueError, 'expected 1 Turnip anchor, found 0'):
            self.apply()
        self.assertEqual(before, [p.read_bytes() for p in (self.home, self.launch)])

    def test_duplicate_home_anchor_is_rejected(self):
        self.home.write_text(HOME_SOURCE + PATCH.HOME_OLD + '\n')
        with self.assertRaisesRegex(ValueError, 'found 2'):
            self.apply()
        self.assertEqual(self.launch.read_text(), LAUNCH_SOURCE)

    def test_partial_patch_marker_is_rejected(self):
        self.launch.write_text(LAUNCH_SOURCE + PATCH.LAUNCH_MARKER + '\n')
        with self.assertRaisesRegex(ValueError, 'incomplete or duplicate'):
            self.apply()
        self.assertEqual(self.home.read_text(), HOME_SOURCE)

    def test_invalid_python_keeps_both_originals(self):
        self.launch.write_text(LAUNCH_SOURCE + 'invalid syntax !!!\n')
        with self.assertRaises(SyntaxError):
            self.apply()
        self.assertEqual(self.home.read_text(), HOME_SOURCE)

    def test_symlink_is_rejected(self):
        other = self.root / 'other'
        other.write_text(LAUNCH_SOURCE)
        self.launch.unlink()
        self.launch.symlink_to(other)
        with self.assertRaisesRegex(ValueError, 'regular file'):
            self.apply()
        self.assertEqual(other.read_text(), LAUNCH_SOURCE)

    def test_cli_anchor_failure_returns_nonzero(self):
        self.launch.write_text('pass\n')
        result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--tweaks', str(self.home),
                                 '--launcher', str(self.launch)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('expected 1 Turnip anchor, found 0', result.stderr)
        self.assertEqual(self.home.read_text(), HOME_SOURCE)

    def test_discovery_uses_decky_home_instead_of_root_or_vendor_home(self):
        self.apply()
        for env, expected in (({'HOME': '/root', 'DECKY_USER_HOME': '/home/Gold'}, '/home/Gold'),
                              ({'HOME': '/root'}, '/var/home/armada')):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                namespace = {'armada_turnip': SimpleNamespace(list_drivers=lambda home: str(home))}
                exec(self.home.read_text(), namespace)
                self.assertEqual(namespace['turnip_drivers'](), expected)

    def run_launcher(self, env, settings, manifests=(CUSTOM,)):
        self.apply()
        namespace = {'armada_turnip': SimpleNamespace(STABLE='stable'),
                     'turnip_manifests': lambda driver: manifests}
        with patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()):
            exec(self.launch.read_text(), namespace)
            namespace['apply_turnip'](settings)
            return {k: os.environ[k] for k in ('VK_DRIVER_FILES', 'VK_ICD_FILENAMES')
                    if k in os.environ}

    def test_pick_replaces_inherited_stock_and_sets_both_vulkan_variables(self):
        for env in ({}, {'VK_DRIVER_FILES': STOCK}, {'VK_ICD_FILENAMES': STOCK},
                    {'VK_DRIVER_FILES': STOCK, 'VK_ICD_FILENAMES': STOCK}):
            with self.subTest(env=env):
                result = self.run_launcher(env, {'turnipDriver': 'user:droiddeck-turnip'})
                self.assertEqual(result, {'VK_DRIVER_FILES': CUSTOM, 'VK_ICD_FILENAMES': CUSTOM})

    def test_nonstock_inherited_driver_always_wins(self):
        for env in ({'VK_DRIVER_FILES': '/user/pinned.json'},
                    {'VK_DRIVER_FILES': STOCK, 'VK_ICD_FILENAMES': '/user/pinned.json'},
                    {'VK_ICD_FILENAMES': ''}):
            with self.subTest(env=env):
                self.assertEqual(self.run_launcher(env, {'turnipDriver': 'user:droiddeck-turnip'}), env)

    def test_explicit_settings_environment_wins_even_when_it_selects_stock(self):
        for key in ('VK_DRIVER_FILES', 'VK_ICD_FILENAMES'):
            env = {key: STOCK}
            with self.subTest(key=key):
                settings = {'turnipDriver': 'user:droiddeck-turnip', 'env': env}
                self.assertEqual(self.run_launcher(env, settings), env)

    def test_stable_missing_and_invalid_pick_keep_default(self):
        env = {'VK_DRIVER_FILES': STOCK}
        for driver in (None, '', 'stable', 1):
            with self.subTest(driver=driver):
                self.assertEqual(self.run_launcher(env, {'turnipDriver': driver}), env)
        for manifests in (None, [], ['/invalid:path.json']):
            with self.subTest(manifests=manifests):
                self.assertEqual(self.run_launcher(env, {'turnipDriver': 'user:missing'}, manifests), env)


if __name__ == '__main__':
    unittest.main()
