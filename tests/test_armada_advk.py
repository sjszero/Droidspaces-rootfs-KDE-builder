import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('advk_install', ROOT / 'scripts/armada/anland/advk/install.py')
INSTALL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(INSTALL)
class AdvkInstall(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'root'
        self.stage = self.base / 'stage'
        self.lib = self.stage / 'usr/lib64/libvulkan_advk.so'
        self.lib.parent.mkdir(parents=True)
        elf = bytearray(64)
        elf[:6] = b'\x7fELF\x02\x01'
        elf[18:20] = b'\xb7\x00'
        self.lib.write_bytes(elf + b'/dev/kgsl-3d0')
        self.manifest = self.stage / 'usr/share/vulkan/icd.d/advk_icd.aarch64.json'
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(json.dumps({'file_format_version':'1.0.1','ICD':{'api_version':'1.4.370','library_path':'/usr/lib64/libvulkan_advk.so'}}))
        self.legacy = self.root / 'usr/lib64/libvulkan_chromavk.so'
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_bytes(b'legacy-do-not-overwrite')
        self.default = self.root / 'usr/share/vulkan/icd.d/freedreno_icd.aarch64.json'
        self.default.parent.mkdir(parents=True)
        self.old = json.dumps({'file_format_version':'1.0.1','ICD':{'api_version':'1.3.999','library_path':'/usr/lib64/libvulkan_freedreno.so'}})
        self.default.write_text(self.old)
        self.egl = self.root / 'usr/lib64/libEGL_mesa.so.0'
        self.egl.write_bytes(b'container-egl-must-stay')
    def install(self, select=True):
        INSTALL.install(self.stage, self.root, select)
    def test_default_and_fallback(self):
        self.install()
        self.assertEqual(json.loads(self.default.read_text())['ICD']['library_path'], '/usr/lib64/libvulkan_advk.so')
        fallback = json.loads((self.root/'usr/share/armada/vulkan/chromavk_icd.aarch64.json').read_text())
        self.assertEqual(fallback['ICD']['api_version'], '1.3.999')
        self.assertEqual(fallback['ICD']['library_path'], '/usr/lib64/libvulkan_chromavk.so')
    def test_opt_in_only_leaves_default_unchanged(self):
        self.install(False)
        self.assertEqual(self.default.read_text(),self.old)
    def test_idempotent(self):
        self.install();before={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()};self.install()
        self.assertEqual(before,{str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
    def test_preserve_container_and_legacy(self):
        self.install()
        self.assertEqual(self.legacy.read_bytes(), b'legacy-do-not-overwrite')
        self.assertEqual(self.egl.read_bytes(), b'container-egl-must-stay')
        self.assertFalse((self.root/'usr/lib64/libgbm.so.1').exists())
    def test_bad_binary_fails_before_write(self):
        self.lib.write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'AArch64'): self.install()
        self.assertEqual(self.default.read_text(),self.old)
        self.assertFalse((self.root/'usr/lib64/libvulkan_advk.so').exists())
    def test_non_kgsl_fails_before_write(self):
        self.lib.write_bytes(self.lib.read_bytes().replace(b'/dev/kgsl-3d0',b'/dev/no-device'))
        with self.assertRaisesRegex(ValueError,'KGSL'):self.install()
        self.assertEqual(self.default.read_text(),self.old)
    def test_missing_legacy_fails_before_write(self):
        self.legacy.unlink()
        with self.assertRaisesRegex(ValueError,'fallback'):self.install()
        self.assertFalse((self.root/'usr/lib64/libvulkan_advk.so').exists())
    def test_unknown_default_is_not_overwritten(self):
        self.default.write_text(self.old.replace('libvulkan_freedreno.so','libcustom.so'))
        with self.assertRaisesRegex(ValueError,'unknown'):self.install()
        self.assertFalse((self.root/'usr/lib64/libvulkan_advk.so').exists())
    def test_symlink_default_fails_before_install(self):
        self.default.unlink();self.default.symlink_to(self.manifest)
        with self.assertRaisesRegex(ValueError,'unknown|symlink'):self.install()
        self.assertFalse((self.root/'usr/lib64/libvulkan_advk.so').exists())
    def test_docker_builds_only_advk_and_checks_dependencies(self):
        docker=(ROOT/'ArmadaOS.Dockerfile').read_text();block=docker.split("RUN <<'EOF_ADVK'",1)[1].split('EOF_ADVK',1)[0]
        self.assertIn('bindgen-cli',block);self.assertIn('--select-default',block);self.assertIn('ldd /usr/lib64/libvulkan_advk.so',block)
        script=(ROOT/'scripts/armada/anland/advk/build.sh').read_text();self.assertIn('-Dgallium-drivers=',script);self.assertIn('--wrap-mode=nodownload',script)
    def test_pin_agrees_across_dockerfile_sources_and_build_script(self):
        # ADVK_COMMIT lives in three places; a partial bump silently builds a
        # driver that does not match the recorded revision.
        import re
        docker = (ROOT / 'ArmadaOS.Dockerfile').read_text()
        arg = re.search(r'^ARG ADVK_COMMIT=([0-9a-f]{40})$', docker, re.M)
        self.assertIsNotNone(arg, 'ARG ADVK_COMMIT missing from ArmadaOS.Dockerfile')
        sources = json.loads((ROOT / 'scripts/armada/anland/advk/sources.json').read_text())
        script = (ROOT / 'scripts/armada/anland/advk/build.sh').read_text()
        revision = re.search(r'^REVISION=([0-9a-f]{40})$', script, re.M)
        self.assertIsNotNone(revision, 'REVISION missing from advk/build.sh')
        self.assertEqual(arg.group(1), sources['revision'])
        self.assertEqual(arg.group(1), revision.group(1))
        self.assertEqual(sources['repository'],
                         'https://github.com/Project-ChromaOS/Mesa-Chromaos.git')
        self.assertEqual(sources['driver'], 'advk')
        self.assertEqual(sources['kernel_driver'], 'kgsl')
        # The PRISM launcher falls back to ChromaVK because of this: if a future
        # ADVK starts exposing the extension, the fallback must be revisited.
        self.assertIs(sources['prism_extension'], False)
if __name__=='__main__': unittest.main()
