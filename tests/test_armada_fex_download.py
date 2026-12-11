"""Exercise FEX submodule transport recovery without installing build dependencies."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'scripts/armada/fex/build-fex.sh'
MIRROR = 'https://mirror.invalid/https://github.com'
SUBMODULES = [
    'External/Catch2', 'External/Vulkan-Headers', 'External/drm-headers',
    'External/fmt', 'External/jemalloc_glibc', 'External/range-v3',
    'External/rpmalloc', 'External/tracy', 'External/unordered_dense',
    'External/vixl', 'External/xxhash', 'External/zydis',
    'Source/Common/cpp-optparse',
]

GIT_STUB = '''#!/usr/bin/python3
import json
import os
from pathlib import Path
import sys
log = Path(os.environ['FEX_TEST_GIT_LOG'])
calls = log.read_text().splitlines() if log.exists() else []
with log.open('a') as stream:
    stream.write(json.dumps(sys.argv[1:]) + '\\n')
results = json.loads(os.environ['FEX_TEST_RESULTS'])
result = results[len(calls)] if len(calls) < len(results) else 99
if result:
    print('fatal: The requested URL returned error: 429', file=sys.stderr)
sys.exit(result)
'''

SLEEP_STUB = '''#!/usr/bin/python3
import os
from pathlib import Path
import sys
with Path(os.environ['FEX_TEST_SLEEP_LOG']).open('a') as stream:
    stream.write(sys.argv[1] + '\\n')
'''


class SubmoduleDownloads(unittest.TestCase):
    def setUp(self):
        cache = Path.home() / '.cache/armada-fex-download-tests'
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name, source in [('git', GIT_STUB), ('sleep', SLEEP_STUB)]:
            path = self.bin / name
            path.write_text(source)
            path.chmod(0o755)
        source = BUILD.read_text()
        self.function = ('prepare_submodules() {\n' + source.split(
            'prepare_submodules() {\n', 1)[1].split('\nprepare_submodules\n', 1)[0])

    def download(self, results, mirror=MIRROR):
        env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                   MIRROR=mirror, SRC=str(self.root / 'FEX'),
                   FEX_TEST_RESULTS=json.dumps(results),
                   FEX_TEST_GIT_LOG=str(self.root / 'git.jsonl'),
                   FEX_TEST_SLEEP_LOG=str(self.root / 'sleep.log'))
        result = subprocess.run(
            ['bash', '-eu', '-c', self.function + '\nprepare_submodules\necho download-complete\n'],
            env=env, capture_output=True, text=True, timeout=10)
        calls = [json.loads(line) for line in (self.root / 'git.jsonl').read_text().splitlines()]
        sleep_log = self.root / 'sleep.log'
        delays = sleep_log.read_text().splitlines() if sleep_log.exists() else []
        for args in calls:
            self.assertEqual(args[:2], ['-C', str(self.root / 'FEX')])
            index = args.index('submodule')
            self.assertEqual(args[index:], [
                'submodule', 'update', '--init', '--recursive', '--depth', '1', *SUBMODULES])
        return result, calls, delays

    def test_healthy_mirror_needs_no_retry(self):
        result, calls, delays = self.download([0])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn('url.' + MIRROR + '.insteadOf=https://github.com', calls[0])
        self.assertEqual(delays, [])

    def test_mirror_429_falls_back_without_mirror_rewrite(self):
        result, calls, delays = self.download([128, 0])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 2)
        self.assertIn('-c', calls[0])
        self.assertNotIn('-c', calls[1])
        self.assertIn('mirrored submodule transport failed, retrying directly', result.stderr)
        self.assertEqual(delays, [])

    def test_direct_mode_skips_mirror(self):
        result, calls, delays = self.download([0], mirror='https://github.com')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 1)
        self.assertNotIn('-c', calls[0])
        self.assertEqual(delays, [])

    def test_transient_direct_failures_recover_with_backoff(self):
        result, calls, delays = self.download([128, 128, 128, 0])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 4)
        self.assertTrue(all('-c' not in args for args in calls[1:]))
        self.assertEqual(delays, ['5', '10'])
        self.assertIn('download-complete', result.stdout)

    def test_exhausted_retries_stop_before_downstream_work(self):
        result, calls, delays = self.download([128, 128, 128, 128])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(calls), 4)
        self.assertEqual(delays, ['5', '10'])
        self.assertNotIn('download-complete', result.stdout)
        self.assertIn('could not fetch required submodules from GitHub after 3 attempts', result.stderr)

    def test_docker_passes_direct_transport_and_stops_on_failure(self):
        dockerfile = (ROOT / 'ArmadaOS.Dockerfile').read_text()
        invocation = next(line for line in dockerfile.splitlines()
                          if '/usr/local/libexec/fex/build-fex.sh --jobs' in line)
        stub = self.root / 'build-fex'
        stub.write_text('#!/bin/sh\nprintf "%s\\n" "$FEX_MIRROR" > "$FEX_TEST_MIRROR"\n'
                        'exit "$FEX_TEST_STATUS"\n')
        stub.chmod(0o755)
        command = invocation.replace('/usr/local/libexec/fex/build-fex.sh', str(stub))
        for status in (0, 37):
            with self.subTest(status=status):
                observed = self.root / 'mirror'
                env = dict(os.environ, FEX_MIRROR=MIRROR, FEX_TEST_MIRROR=str(observed),
                           FEX_TEST_STATUS=str(status))
                result = subprocess.run(['sh', '-eu', '-c', command + '\necho downstream\n'],
                                        env=env, text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(observed.read_text(), 'https://github.com\n')
                self.assertEqual('downstream' in result.stdout, status == 0)

    def test_direct_failures_are_bounded(self):
        result, calls, delays = self.download([128, 128, 128], mirror='https://github.com')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all('-c' not in args for args in calls))
        self.assertEqual(delays, ['5', '10'])
        self.assertNotIn('mirrored submodule transport failed', result.stderr)
        self.assertNotIn('download-complete', result.stdout)


if __name__ == '__main__':
    unittest.main()
