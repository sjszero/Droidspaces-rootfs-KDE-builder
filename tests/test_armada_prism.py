"""Ensure optional PRISM mounts and the game wrapper stay scoped."""
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'scripts/lib/rootfs-config.sh'
GAME = ROOT / 'scripts/armada/anland/armada-prism.sh'
INPUT = '/dev/input:/dev/input:ro'
IPC = '/data/local/anland-prism:/run/anland-prism:ro'


class PrismTest(unittest.TestCase):
    def mounts(self, target='ArmadaOS', backend='anland-wayland', gpu='true', desktop='kde'):
        text = subprocess.check_output([
            'bash', '-c', 'source "$1" && write_rootfs_config /dev/stdout "$2" "$3" none false "$4" false "$5"',
            'config', CONFIG, desktop, backend, gpu, target], text=True)
        return [s.split('=', 1)[1] for s in text.splitlines() if s.startswith('bind_mounts=')]

    def test_one_key(self):
        self.assertEqual(self.mounts(), [','.join((INPUT, IPC))])

    def test_other_flavours(self):
        self.assertEqual(self.mounts(gpu='false'), [INPUT])
        self.assertEqual(self.mounts(backend='x11'), [INPUT])
        self.assertEqual(self.mounts(target='Fedora-44'), [])
        self.assertEqual(self.mounts(target='Fedora-44', desktop='anland-next'), ['/data/local/tmp/awl:/run/anland'])

    def test_game(self):
        def run(**kw):
            env = dict(PATH=os.defpath, PRISMD_SOCKET=sock, PRISM_SR_MODEL=str(model), **kw)
            text = subprocess.check_output(['bash', GAME, 'env'], env=env, text=True)
            return dict(s.split('=', 1) for s in text.splitlines() if '=' in s)
        with tempfile.TemporaryDirectory() as root, socket.socket(socket.AF_UNIX) as listener:
            sock = root + '/prismd.sock'
            model = Path(root) / 'test.bin'
            self.assertEqual(run()['PRISM_NPU'], '0')
            self.assertNotIn('PRISM_NN_SR', run())
            listener.bind(sock)
            model.touch()
            self.assertEqual(run()['PRISM_NPU'], '1')
            # The K1 model lifts shadows across the frame, which reads as a glow
            # over the game: it has to be opted into, not defaulted on.
            self.assertEqual(run()['PRISM_NN_SR'], '0')
            self.assertEqual(run(PRISM_NN_SR='1')['PRISM_NN_SR'], '1')
            self.assertNotIn('CHROMAPRISM_FG', run())
            override = run(PRISM_NPU='0', PRISM_NN_SR='0', CHROMAPRISM='1080p')
            self.assertEqual([override[k] for k in ('PRISM_NPU', 'PRISM_NN_SR', 'CHROMAPRISM')], ['0', '0', '1080p'])
            self.assertEqual(subprocess.run(['bash', GAME], capture_output=True).returncode, 64)
    def test_advk_default_still_selects_chromavk_for_prism(self):
        """ADVK exposes no VK_CHROMA_prism, so an explicit PRISM launch must fall
        back to the retained ChromaVK ICD without clobbering a custom driver."""
        with tempfile.TemporaryDirectory() as root:
            r = Path(root)
            legacy = r / 'usr/share/armada/vulkan/chromavk_icd.aarch64.json'
            advk = r / 'usr/share/armada/vulkan/advk_icd.aarch64.json'
            stock = r / 'usr/share/vulkan/icd.d/freedreno_icd.aarch64.json'
            for path in (legacy, advk, stock):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{}')
            custom = r / 'custom_icd.json'
            custom.write_text('{}')
            def run(**kw):
                env = dict(PATH=os.defpath, HOME=root, ARMADA_VULKAN_ROOT=root,
                           PRISM_SR_MODEL=str(r / 'test.bin'), **kw)
                text = subprocess.check_output(['bash', GAME, 'env'], env=env, text=True)
                return dict(s.split('=', 1) for s in text.splitlines() if '=' in s)
            # Unset -> the launcher pins the ChromaVK fallback for this game only.
            env = run()
            self.assertEqual(env['VK_DRIVER_FILES'], str(legacy))
            self.assertEqual(env['VK_ICD_FILENAMES'], str(legacy))
            # The session stock manifest (ADVK once --select-default ran) is not a
            # user override, so it is still replaced by the fallback.
            self.assertEqual(run(VK_DRIVER_FILES=str(stock))['VK_DRIVER_FILES'], str(legacy))
            self.assertEqual(run(VK_ICD_FILENAMES=str(advk))['VK_ICD_FILENAMES'], str(legacy))
            # A separately selected per-game ICD is left alone.
            self.assertEqual(run(VK_DRIVER_FILES=str(custom))['VK_DRIVER_FILES'], str(custom))
            # No retained ChromaVK manifest -> no override is invented.
            legacy.unlink()
            self.assertNotIn('VK_DRIVER_FILES', run())
