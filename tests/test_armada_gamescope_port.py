import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
ROOT=Path(__file__).resolve().parents[1]
DIR=ROOT/'scripts/armada/anland/gamescope-port'
spec=importlib.util.spec_from_file_location('gamescope_port',DIR/'apply.py')
PORT=importlib.util.module_from_spec(spec);spec.loader.exec_module(PORT)
class GamescopePort(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name);self.root=self.base/'tree';self.root.mkdir();self.bundle=self.base/'bundle';self.bundle.mkdir()
        self.before=b'old\n';self.after=b'new\n';self.file=self.root/'file.txt';self.file.write_bytes(self.before)
        patch=b'diff --git a/file.txt b/file.txt\n--- a/file.txt\n+++ b/file.txt\n@@ -1 +1 @@\n-old\n+new\n'
        (self.bundle/'anland-port.patch').write_bytes(patch)
        self.lock={'base_revision':'a'*40,'patch_sha256':hashlib.sha256(patch).hexdigest(),'files':{'file.txt':{'before':hashlib.sha256(self.before).hexdigest(),'after':hashlib.sha256(self.after).hexdigest()}}}
        (self.bundle/'lock.json').write_text(json.dumps(self.lock));self.patcher=mock.patch.object(PORT,'HERE',self.bundle);self.patcher.start();self.addCleanup(self.patcher.stop)
        self.head=mock.patch.object(PORT.subprocess,'check_output',return_value='a'*40+'\n');self.head.start();self.addCleanup(self.head.stop)
    def apply(self):
        with contextlib.redirect_stdout(io.StringIO()):PORT.apply(self.root)
    def test_apply_and_idempotent(self):
        self.apply();self.assertEqual(self.file.read_bytes(),self.after);self.apply()
    def test_unknown_edit_fails_without_write(self):
        self.file.write_bytes(b'user edit')
        with self.assertRaisesRegex(ValueError,'local edit'):self.apply()
        self.assertEqual(self.file.read_bytes(),b'user edit')
    def test_bad_patch_hash(self):
        (self.bundle/'anland-port.patch').write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError,'hash'):self.apply()
        self.assertEqual(self.file.read_bytes(),self.before)
    def test_wrong_revision(self):
        with mock.patch.object(PORT.subprocess,'check_output',return_value='b'*40):
            with self.assertRaisesRegex(ValueError,'revision'):self.apply()
    def test_symlink_rejected(self):
        self.file.unlink();self.file.symlink_to(self.bundle/'lock.json')
        with self.assertRaisesRegex(ValueError,'unsafe'):self.apply()
    def test_manifest_matches_bundled_patch(self):
        lock=json.loads((DIR/'lock.json').read_text());self.assertEqual(lock['patch_sha256'],hashlib.sha256((DIR/'anland-port.patch').read_bytes()).hexdigest());self.assertEqual(lock['native_patch_count'],44)
        docker=(ROOT/'ArmadaOS.Dockerfile').read_text();self.assertEqual(docker.count(lock['gamescope']),2);self.assertIn('ARG ANLAND_COMMIT='+lock['base_revision'],docker);self.assertNotIn('push the ported anland',docker)
if __name__=='__main__':unittest.main()
