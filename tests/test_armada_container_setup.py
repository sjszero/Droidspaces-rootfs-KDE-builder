"""Offline regression tests for desktop repair permissions and safe replacement.

Run as root to exercise real 0:0 ownership on isolated fixtures. No host service
is started or stopped, and all substituted system paths stay inside the fixture.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import json

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/armada/container-setup/armada-container-setup.sh'
SOURCE = SCRIPT.read_text()
HELPERS = SOURCE[SOURCE.index('render_template()'):SOURCE.index('# ---------- 检查 ----------')]


@unittest.skipUnless(os.geteuid() == 0, 'real root ownership requires root')
class Fixture(unittest.TestCase):
    def setUp(self):
        cache = ROOT.parent / '.cache/armada-container-setup-tests'
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.template = self.root / 'template.sh'
        self.template.write_text('#!/bin/bash\nprintf "%s\\n" "__DS_USER__"\n')
        self.template.chmod(0o644)
        self.target = self.root / 'installed.sh'
        self.target.write_text('#!/bin/bash\nprintf "%s\\n" "Gold"\n')
        self.target.chmod(0o755)
        self.original = self.target.read_bytes()

    def run_helper(self, command):
        script = ('STATE=$1\nDS_USER=Gold\nSUDO=\nlog() { :; }\n' + HELPERS + '\n' + command)
        return subprocess.run(['bash', '-u', '-c', script, 'test', str(self.root),
                               str(self.template), str(self.target)], capture_output=True,
                              text=True, timeout=5)

    def assert_intact(self):
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.target.stat().st_mode & 0o7777, 0o755)
        self.assertEqual(list(self.root.glob('.template.*')), [])
        self.assertEqual(list(self.root.glob('installed.sh.*')), [])


class FilePermissions(Fixture):
    def test_identical_script_with_bad_mode_is_rejected(self):
        self.target.chmod(0o644)
        self.assertNotEqual(self.run_helper('same_as_template "$2" "$3" 0755').returncode, 0)

    def test_identical_script_with_bad_owner_is_rejected(self):
        os.chown(self.target, 1001, 1001)
        self.assertNotEqual(self.run_helper('same_as_template "$2" "$3" 0755').returncode, 0)

    def test_valid_script_and_config_have_distinct_modes(self):
        self.assertEqual(self.run_helper('same_as_template "$2" "$3" 0755').returncode, 0)
        self.assertNotEqual(self.run_helper('same_as_template "$2" "$3" 0644').returncode, 0)
        self.target.chmod(0o644)
        self.assertEqual(self.run_helper('same_as_template "$2" "$3" 0644').returncode, 0)

    def test_install_normalizes_owner_and_mode_without_source_execute_bit(self):
        os.chown(self.target, 1001, 1001)
        self.target.chmod(0o644)
        result = self.run_helper('install_template "$2" "$3" 0755')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.target.stat().st_uid, self.target.stat().st_gid), (0, 0))
        self.assert_intact()

    def test_bad_bash_preserves_destination(self):
        self.template.write_text('#!/bin/bash\nif then\n')
        self.assertNotEqual(self.run_helper('install_template "$2" "$3" 0755').returncode, 0)
        self.assert_intact()

    def test_missing_source_preserves_destination(self):
        self.template.unlink()
        self.assertNotEqual(self.run_helper('install_template "$2" "$3" 0755').returncode, 0)
        self.assert_intact()

    def test_partial_render_failure_preserves_destination(self):
        result = self.run_helper('render_template() { printf partial; return 7; }\n'
                                 'install_template "$2" "$3" 0755')
        self.assertNotEqual(result.returncode, 0)
        self.assert_intact()

    def test_install_failure_preserves_destination_and_cleans_stage(self):
        result = self.run_helper('install() { printf partial > "${@: -1}"; return 9; }\n'
                                 'install_template "$2" "$3" 0755')
        self.assertNotEqual(result.returncode, 0)
        self.assert_intact()

    def test_content_verification_failure_preserves_destination(self):
        result = self.run_helper('cmp() { return 1; }\ninstall_template "$2" "$3" 0755')
        self.assertNotEqual(result.returncode, 0)
        self.assert_intact()

    def test_rename_failure_preserves_destination_and_cleans_stage(self):
        result = self.run_helper('mv() { return 18; }\ninstall_template "$2" "$3" 0755')
        self.assertNotEqual(result.returncode, 0)
        self.assert_intact()

    def test_symlink_is_not_followed_or_replaced(self):
        real = self.root / 'real-script'
        self.target.rename(real)
        self.target.symlink_to(real)
        for command in ('install_template "$2" "$3" 0755', 'set_system_file_mode "$3" 0755'):
            self.assertNotEqual(self.run_helper(command).returncode, 0)
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(real.read_bytes(), self.original)

    def test_metadata_only_repair_keeps_existing_content(self):
        self.target.write_text('custom MangoHud session content\n')
        original = self.target.read_bytes()
        os.chown(self.target, 1001, 1001)
        self.target.chmod(0o644)
        result = self.run_helper('set_system_file_mode "$3" 0755')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.target.read_bytes(), original)
        self.assertEqual((self.target.stat().st_uid, self.target.stat().st_gid), (0, 0))
        self.assertEqual(self.target.stat().st_mode & 0o7777, 0o755)

    def test_missing_session_is_not_created(self):
        self.target.unlink()
        self.assertNotEqual(self.run_helper('set_system_file_mode "$3" 0755').returncode, 0)
        self.assertFalse(self.target.exists())


@unittest.skipUnless(os.geteuid() == 0, 'real root ownership requires root')
class RepairRunner(Fixture):
    def setUp(self):
        super().setUp()
        self.data = self.root / 'data'
        (self.data / 'armada-container-setup/repo/scripts').mkdir(parents=True)
        self.binary = self.root / 'bin'
        self.binary.mkdir()
        sudo = self.binary / 'sudo'
        sudo.write_text('#!/bin/bash\ncase "$1" in -n|-A) shift;; esac\nexec "$@"\n')
        sudo.chmod(0o755)
        mapped = SOURCE.replace('/usr/share/gamescope-session-plus/gamescope-session-plus', str(self.target))
        self.runner = self.root / 'runner.sh'
        self.runner.write_text(mapped)
        self.env = dict(os.environ, XDG_DATA_HOME=str(self.data), DS_USER_OVERRIDE='Gold',
                        PATH=str(self.binary) + ':' + os.environ['PATH'])

    def run_item(self, check=False):
        args = ['bash', str(self.runner), '--no-sync', '--json', '--only', 'gamescope-session-permissions']
        if check:
            args.append('--check-only')
        result = subprocess.run(args, env=self.env, text=True, capture_output=True, timeout=5)
        return result.returncode, json.loads(result.stdout)

    def test_check_reports_bad_mode_without_modifying_file(self):
        self.target.chmod(0o644)
        rc, doc = self.run_item(check=True)
        self.assertEqual(rc, 4)
        self.assertEqual(doc['items'][0]['status'], 'todo')
        self.assertEqual(self.target.stat().st_mode & 0o7777, 0o644)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_fix_reports_fixed_then_ok_without_content_change(self):
        self.target.chmod(0o644)
        os.chown(self.target, 1001, 1001)
        rc, doc = self.run_item()
        self.assertEqual((rc, doc['items'][0]['status']), (0, 'fixed'))
        self.assert_intact()
        stamp = self.target.stat().st_ctime_ns
        rc, doc = self.run_item()
        self.assertEqual((rc, doc['items'][0]['status']), (0, 'ok'))
        self.assertEqual(self.target.stat().st_ctime_ns, stamp)

    def test_missing_session_reports_failure(self):
        self.target.unlink()
        rc, doc = self.run_item()
        self.assertEqual((rc, doc['items'][0]['status']), (1, 'failed'))
        self.assertFalse(self.target.exists())


if __name__ == '__main__':
    unittest.main()
