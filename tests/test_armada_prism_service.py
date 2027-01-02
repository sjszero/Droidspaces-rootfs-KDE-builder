"""PRISM protocol, dropped Decky groups, and independent status refresh regressions."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DECKY = ROOT / 'scripts/armada/pinned-inputs/prism/decky'

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class PrismServiceTest(unittest.TestCase):
    def setUp(self):
        self.profiles = load('prism_service_test', DECKY / 'py_modules/armada_prism.py')
        self.denied = {'status': 'permission_denied', 'path': self.profiles.SOCKETS[0], 'via': 'plugin'}

    def response(self, payload):
        """A real UNIX socket, including fragmented replies and premature EOF."""
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'prism.sock')
            requests = []
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(path)
                server.listen(1)
                server.settimeout(2)
                def reply():
                    with server.accept()[0] as client:
                        client.settimeout(2)
                        request = bytearray()
                        while len(request) < 24:
                            part = client.recv(24 - len(request))
                            if not part:
                                break
                            request.extend(part)
                        requests.append(bytes(request))
                        for chunk in payload:
                            client.sendall(chunk)
                thread = threading.Thread(target=reply, daemon=True)
                thread.start()
                try:
                    with patch.object(self.profiles, 'SOCKETS', (str(Path(directory) / 'missing'), path)):
                        result = self.profiles.probe_service()
                finally:
                    thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertEqual(requests, [self.profiles.WIRE.pack(self.profiles.MAGIC, 1, 0, 0, 0, 0)])
                return result

    def test_real_ping_and_second_socket(self):
        header = self.profiles.WIRE.pack(self.profiles.MAGIC, 0, 0, 0, 0, 0)
        self.assertEqual(self.response([header[:5], header[5:]])['status'], 'available')

    def test_bad_magic_status_and_payload_lengths(self):
        magic = self.profiles.MAGIC
        for values in [(0, 0, 0, 0, 0, 0), (magic, 1, 0, 0, 0, 0),
                       (magic, 0, 0, 0, 8, 0), (magic, 0, 0, 0, 0, 4)]:
            with self.subTest(values=values):
                self.assertEqual(self.response([self.profiles.WIRE.pack(*values)])['status'], 'protocol_error')

    def test_eof_is_not_a_healthy_socket(self):
        self.assertEqual(self.response([b'PRSM'])['status'], 'protocol_error')

    def test_missing_socket(self):
        with patch.object(self.profiles, 'SOCKETS', ('/nonexistent/armada-prism-test.sock',)):
            self.assertEqual(self.profiles.probe_service()['status'], 'unavailable')

    def test_permission_and_timeout_are_distinct(self):
        for error, status in [(PermissionError(), 'permission_denied'), (TimeoutError(), 'timeout')]:
            with self.subTest(status=status), patch.object(self.profiles.socket, 'socket') as connect:
                connect.return_value.__enter__.return_value.connect.side_effect = error
                self.assertEqual(self.profiles.probe_service()['status'], status)

    def delegate(self, output, return_error=None):
        completed = subprocess.CompletedProcess([], 0, json.dumps(output), '')
        return patch.object(self.profiles.subprocess, 'run', return_value=completed, side_effect=return_error)

    def test_dropped_groups_use_user_manager_without_root_or_pyinstaller_env(self):
        available = {'status': 'available', 'path': self.profiles.SOCKETS[0], 'via': 'plugin'}
        with patch.object(self.profiles, 'probe_service', return_value=self.denied), \
             patch.object(self.profiles.os, 'geteuid', return_value=1001), \
             patch.object(self.profiles.os, 'getuid', return_value=1001), \
             patch.dict(os.environ, LD_LIBRARY_PATH='/bad/pyinstaller'), self.delegate(available) as run:
            self.assertEqual(self.profiles.service_status(), {**available, 'via': 'session'})
        args, kwargs = run.call_args
        self.assertEqual(args[0][:2], ['/usr/bin/systemd-run', '--user'])
        self.assertIn('--wait', args[0])
        self.assertIn('--collect', args[0])
        self.assertIn('--property=RuntimeMaxSec=3s', args[0])
        self.assertEqual(args[0][-4:], ['/usr/bin/python3', '-I', str((DECKY / 'py_modules/armada_prism.py').resolve()), '--probe-service'])
        self.assertEqual(kwargs['timeout'], 4)
        self.assertEqual(kwargs['env']['DBUS_SESSION_BUS_ADDRESS'], 'unix:path=/run/user/1001/bus')
        self.assertNotIn('LD_LIBRARY_PATH', kwargs['env'])
        self.assertNotIn('shell', kwargs)

    def test_healthy_direct_probe_does_not_start_a_service(self):
        healthy = {'status': 'available', 'path': self.profiles.SOCKETS[0], 'via': 'plugin'}
        with patch.object(self.profiles, 'probe_service', return_value=healthy), self.delegate(None) as run:
            self.assertEqual(self.profiles.service_status(), healthy)
            run.assert_not_called()

    def test_root_does_not_delegate_to_root_user_manager(self):
        with patch.object(self.profiles, 'probe_service', return_value=self.denied), \
             patch.object(self.profiles.os, 'geteuid', return_value=0), self.delegate(None) as run:
            self.assertEqual(self.profiles.service_status(), self.denied)
            run.assert_not_called()

    def test_session_can_report_service_unavailable(self):
        unavailable = {'status': 'unavailable', 'path': None, 'via': 'plugin'}
        with patch.object(self.profiles, 'probe_service', return_value=self.denied), \
             patch.object(self.profiles.os, 'geteuid', return_value=1001), self.delegate(unavailable):
            self.assertEqual(self.profiles.service_status(), {**unavailable, 'via': 'session'})

    def test_failed_or_invalid_session_probe_never_claims_gpu_fallback(self):
        invalid = [None, {}, {'status': 'available', 'path': None, 'via': 'plugin'},
                   {'status': 'available', 'path': '/untrusted.sock', 'via': 'plugin'},
                   {'status': 'fake', 'path': None, 'via': 'plugin'}]
        for output in invalid:
            with self.subTest(output=output), patch.object(self.profiles, 'probe_service', return_value=self.denied), \
                 patch.object(self.profiles.os, 'geteuid', return_value=1001), self.delegate(output):
                self.assertEqual(self.profiles.service_status(), self.denied)
        for error in [FileNotFoundError(), subprocess.TimeoutExpired('systemd-run', 4),
                      subprocess.CalledProcessError(1, 'systemd-run')]:
            with self.subTest(error=error), patch.object(self.profiles, 'probe_service', return_value=self.denied), \
                 patch.object(self.profiles.os, 'geteuid', return_value=1001), self.delegate(None, error):
                self.assertEqual(self.profiles.service_status(), self.denied)

    def test_status_rpc_does_not_read_or_write_profiles(self):
        with patch.dict(sys.modules, armada_prism=self.profiles):
            ffx = load('prism_service_ffx', DECKY / 'py_modules/armada_ffx.py')
            with patch.dict(sys.modules, armada_ffx=ffx):
                plugin = load('prism_service_backend', DECKY / 'main.py').Plugin()
        with patch.object(self.profiles, 'service_status', return_value=self.denied), \
             patch.object(self.profiles, 'read_profiles', side_effect=AssertionError('read profiles')), \
             patch.object(self.profiles, 'save_profile', side_effect=AssertionError('write profiles')):
            self.assertEqual(asyncio.run(plugin.get_service()), self.denied)

    def test_frontend_refresh_is_scoped_and_cleans_up(self):
        source = (DECKY / 'src/index.tsx').read_text()
        shipped = (DECKY / 'dist/index.js').read_text()
        for text in (source, shipped):
            self.assertIn("'get_service'", text)
            self.assertIn('setTimeout(refresh, 10000)', text)
            self.assertIn('active = false', text)
            self.assertIn('clearTimeout(timer)', text)
            self.assertIn('serviceLabel', text)
        refresh = source.split('const refresh = async () => {', 1)[1].split('}, []);', 1)[0]
        for forbidden in ['setKey(', 'setSharp(', 'setBridge(', 'save_profile', 'get_state']:
            self.assertNotIn(forbidden, refresh)
        label = source.split('function serviceLabel', 1)[1].split('type State', 1)[0]
        self.assertIn('!profile.enabled', label)
        self.assertIn('profile.gpuOnly', label)
        self.assertIn('无法确认游戏会话状态', label)
        self.assertNotIn('无光流服务 · GPU 回退', source)

    @unittest.skipUnless(shutil.which('node'), 'node is needed to execute shipped UI labels')
    def test_execute_shipped_status_labels(self):
        shipped = (DECKY / 'dist/index.js').read_text()
        match = re.search(r'function serviceLabel\(service, profile\) \{.*?^\}', shipped, re.S | re.M)
        self.assertIsNotNone(match)
        script = match.group(0) + r"""
const assert = require('node:assert/strict');
const profile = {enabled: true, gpuOnly: false};
const label = status => serviceLabel({status}, profile);
assert.match(label('available'), /光流服务已响应/);
assert.match(label('available'), /启动时优先 NPU/);
assert.match(label('permission_denied'), /无法确认游戏会话状态/);
assert.doesNotMatch(label('permission_denied'), /GPU/);
assert.match(label('unavailable'), /GPU 回退/);
assert.match(label('timeout'), /响应超时/);
assert.match(label('protocol_error'), /协议异常/);
assert.match(label('probe_error'), /状态未知/);
assert.equal(serviceLabel({status:'available'}, {...profile, gpuOnly:true}), '已强制使用 GPU 光流');
assert.equal(serviceLabel({status:'available'}, {...profile, enabled:false}), 'PRISM 已关闭');
console.log('UI_LABEL_BRANCHES_OK');
"""
        result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('UI_LABEL_BRANCHES_OK', result.stdout)

if __name__ == '__main__':
    unittest.main()
