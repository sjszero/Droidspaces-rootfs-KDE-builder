"""Offline regression tests for Freedom-to-container compatibility adapters."""
import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load_script(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PORT = load_script('armada_box64_port', 'scripts/armada/port-fex-to-box64.py')
STEAM = load_script('armada_steam_patch', 'scripts/armada/configure/patch-armada-steam-desktop.py')
DECKY = load_script('armada_decky_config', 'scripts/armada/configure/configure-armada-decky.py')
PINNED = load_script('armada_pinned_install', 'scripts/armada/configure/install-pinned-armada.py')


class Fixture(unittest.TestCase):
    def setUp(self):
        cache = Path.home() / '.cache/armada-upstream-sync-tests'
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)


class LauncherPort(Fixture):
    def test_named_replacement_preserves_new_thunk_helpers(self):
        source = ('def load_fex_contract():\n    return {}\n\n'
                  'def steam_fex_tool():\n    return True\n\n'
                  'def install_steam_thunk_db():\n    return steam_fex_tool()\n\n'
                  'def cache_dir(name):\n    return name\n')
        failures = []
        result = PORT.replace_functions(source, ('load_fex_contract',),
                                        'def load_box64_contract():\n    return {}\n', failures)
        self.assertEqual(failures, [])
        for name in ('steam_fex_tool', 'install_steam_thunk_db', 'cache_dir'):
            self.assertIn('def ' + name + '(', result)
        compile(result, '<launcher>', 'exec')

    def test_unexpected_helper_between_replacements_is_rejected(self):
        source = ('def first():\n    pass\n'
                  'def helper():\n    pass\n'
                  'def last():\n    pass\n')
        failures = []
        self.assertEqual(PORT.replace_functions(source, ('first', 'last'), '', failures), source)
        self.assertIn('unexpected helper', failures[0])

    def test_missing_and_duplicate_function_names_are_rejected(self):
        for source in ('def other():\n    pass\n',
                       'def target():\n    pass\ndef target():\n    pass\n'):
            with self.subTest(source=source):
                failures = []
                self.assertEqual(PORT.replace_functions(source, ('target',), '', failures), source)
                self.assertTrue(failures)

    def test_anchor_failure_does_not_write_earlier_replacements(self):
        target = self.root / 'config.py'
        target.write_text('first\n')
        failures = []
        with contextlib.redirect_stdout(io.StringIO()):
            PORT.edit(target, [('valid', 'first', 'changed', 1),
                               ('missing', 'absent', 'bad', 1)], failures)
        self.assertTrue(failures)
        self.assertEqual(target.read_text(), 'first\n')

    def test_control_v2_keeps_factory_defaults_and_lazy_sections(self):
        target = self.root / 'config.py'
        target.write_text('from .tweaks import (\n    fex_profile_labels,\n'
                          '    load_fex_contract,\n    load_tweak_defaults,\n)\n'
                          'def build_initial_config():\n    return {\n'
                          '        "fexProfiles": fex_profile_labels(load_fex_contract()),\n    }\n'
                          'def build_profiles_config():\n    return load_tweak_defaults()\n')
        failures = []
        with patch.object(PORT, 'CONFIG', target), contextlib.redirect_stdout(io.StringIO()):
            PORT.port_config(failures)
        result = target.read_text()
        self.assertEqual(failures, [])
        self.assertIn('"box64Profiles": box64_profile_labels(load_box64_contract()),', result)
        self.assertIn('"fexProfiles": fex_profile_labels(load_fex_contract()),', result)
        self.assertIn('def build_profiles_config():\n    return load_tweak_defaults()', result)
        compile(result, str(target), 'exec')

    def staged_paths(self):
        plugin = self.root / 'plugin'
        plugin.mkdir()
        paths = {}
        for name in ('TWEAKS', 'CONFIG', 'DIST', 'LAUNCH', 'DEFAULTS', 'PROFILES', 'FEX_PROFILES'):
            target = self.root / name
            target.write_text('{}\n' if name in ('DEFAULTS', 'PROFILES', 'FEX_PROFILES') else 'VALUE = 1\n')
            paths[name] = target
        return dict(PLUGIN=plugin, **paths), paths

    def test_failed_full_port_leaves_all_originals_intact(self):
        bindings, originals = self.staged_paths()
        before = {name: path.read_bytes() for name, path in originals.items()}

        def fail():
            for name in originals:
                getattr(PORT, name).write_text('changed\n')
            return 1

        with (patch.multiple(PORT, **bindings), patch.object(PORT, 'port', side_effect=fail),
              contextlib.redirect_stderr(io.StringIO())):
            self.assertEqual(PORT.main(), 1)
            for name, path in originals.items():
                self.assertEqual(getattr(PORT, name), path)
        self.assertEqual({name: path.read_bytes() for name, path in originals.items()}, before)
        self.assertEqual(list(self.root.glob('.armada-box64-port-*')), [])

    def test_invalid_generated_python_is_rejected_before_copyback(self):
        bindings, originals = self.staged_paths()
        before = {name: path.read_bytes() for name, path in originals.items()}

        def invalid():
            PORT.LAUNCH.write_text('def broken(\n')
            return 0

        with patch.multiple(PORT, **bindings), patch.object(PORT, 'port', side_effect=invalid):
            with self.assertRaises(SyntaxError):
                PORT.main()
            self.assertEqual(PORT.LAUNCH, originals['LAUNCH'])
        self.assertEqual({name: path.read_bytes() for name, path in originals.items()}, before)


class SteamDesktopPatch(Fixture):
    def setUp(self):
        super().setUp()
        self.launch = self.root / 'usr/libexec/armada/launch-steam'
        self.launch.parent.mkdir(parents=True)
        self.original = '#!/bin/bash\n' + STEAM.ANCHOR + 'exec steam\n'
        self.launch.write_text(self.original)
        self.launch.chmod(0o755)

    def test_patch_is_idempotent_and_shell_syntax_is_valid(self):
        with contextlib.redirect_stdout(io.StringIO()):
            STEAM.patch(self.root)
            patched = self.launch.read_bytes()
            stamp = self.launch.stat().st_mtime_ns
            STEAM.patch(self.root)
        self.assertEqual(self.launch.read_bytes(), patched)
        self.assertEqual(self.launch.stat().st_mtime_ns, stamp)
        self.assertEqual(self.launch.stat().st_mode & 0o777, 0o755)
        self.assertEqual(subprocess.run(['bash', '-n', str(self.launch)], capture_output=True).returncode, 0)

    def test_complete_upstream_patch_is_not_rewritten(self):
        upstream = STEAM.BLOCK + self.original
        self.launch.write_text(upstream)
        with contextlib.redirect_stdout(io.StringIO()):
            STEAM.patch(self.root)
        self.assertEqual(self.launch.read_text(), upstream)

    def test_invalid_anchors_fail_without_writing(self):
        cases = {
            'missing': '#!/bin/bash\nexec steam\n',
            'ambiguous': self.original + STEAM.ANCHOR,
            'partial': STEAM.MARKER + '\n' + self.original,
            'duplicate': STEAM.BLOCK + STEAM.BLOCK + self.original,
            'extra-marker': STEAM.BLOCK + STEAM.MARKER + '\n' + self.original,
        }
        for label, source in cases.items():
            with self.subTest(label=label):
                self.launch.write_text(source)
                result = subprocess.run([sys.executable, str(ROOT /
                    'scripts/armada/configure/patch-armada-steam-desktop.py'),
                    '--root', str(self.root)], text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('expected one Steam debug marker', result.stderr)
                self.assertEqual(self.launch.read_text(), source)


class DeckyContainer(Fixture):
    def setUp(self):
        super().setUp()
        self.sync = self.root / 'usr/lib/decky-loader/armada-decky-sync'
        self.sync.parent.mkdir(parents=True)
        self.sync.write_text('# newer image sync requires an OSTree channel\n')
        with contextlib.redirect_stdout(io.StringIO()):
            PINNED.install(ROOT / 'scripts/armada/pinned-inputs/runtime', self.root)
        self.pinned_sync = self.sync.read_bytes()
        self.loader = self.root / 'usr/share/decky-loader/PluginLoader'
        self.loader.parent.mkdir(parents=True)
        self.loader.write_bytes(b'\x7fELF\x02\x01' + bytes(12) + b'\xb7\x00')
        self.vendor = self.root / 'usr/lib/systemd/system/plugin_loader.service.d/50-armada-decky-channel.conf'
        self.vendor.parent.mkdir(parents=True)
        self.vendor_text = ('[Service]\nExecStartPre=-/usr/lib/decky-loader/armada-decky-sync --loader-start\n'
                            'ReadOnlyPaths=/var/home/armada/homebrew/services\n')
        self.vendor.write_text(self.vendor_text)
        self.mask = self.root / 'etc/systemd/system/plugin_loader.service.d/50-armada-decky-channel.conf'
        self.mask.parent.mkdir(parents=True)

    def configure(self, user='Gold'):
        with contextlib.redirect_stdout(io.StringIO()):
            DECKY.configure(user, self.root, download=lambda *_: self.fail('native ARM64 loader should not download'))

    def test_pinned_sync_replaces_image_script_and_accepts_container_accounts(self):
        self.assertNotIn(b'OSTree channel', self.pinned_sync)
        self.assertEqual(self.sync.stat().st_mode & 0o777, 0o755)
        for user in ('Gold', 'player_2'):
            with self.subTest(user=user):
                self.configure(user)
                text = self.sync.read_text()
                self.assertIn(f'user_name={user}\n', text)
                self.assertIn('homebrew="/home/${user_name}/homebrew"\n', text)
                dropin = self.mask.with_name('zz-armada-container.conf').read_text()
                self.assertIn(f'ExecStart=/home/{user}/homebrew/services/PluginLoader\n', dropin)
                self.assertIn(f'Environment=DECKY_USER_HOME=/home/{user}\n', dropin)
        self.assertEqual(self.vendor.read_text(), self.vendor_text)
        self.assertEqual(self.loader.stat().st_mode & 0o777, 0o755)

    def test_channel_mask_handles_existing_entries_and_remains_idempotent(self):
        other = self.mask.with_name('60-custom.conf')
        other.write_text('[Service]\nEnvironment=CUSTOM=1\n')
        for state in ('absent', 'regular', 'other-symlink', 'masked'):
            with self.subTest(state=state):
                self.mask.unlink(missing_ok=True)
                if state == 'regular':
                    self.mask.write_text(self.vendor_text)
                elif state == 'other-symlink':
                    self.mask.symlink_to(other)
                elif state == 'masked':
                    self.mask.symlink_to('/dev/null')
                self.configure()
                self.assertTrue(self.mask.is_symlink())
                self.assertEqual(self.mask.readlink(), Path('/dev/null'))
                before = self.mask.lstat()
                content = self.sync.read_bytes()
                self.configure()
                self.assertEqual((self.mask.lstat().st_ino, self.mask.lstat().st_mtime_ns),
                                 (before.st_ino, before.st_mtime_ns))
                self.assertEqual(self.sync.read_bytes(), content)
                self.assertEqual(self.vendor.read_text(), self.vendor_text)
                self.assertEqual(other.read_text(), '[Service]\nEnvironment=CUSTOM=1\n')


if __name__ == '__main__':
    unittest.main()
