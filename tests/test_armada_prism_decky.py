"""Replay the pinned Decky plugin with a fake Steam library and real launch dispatcher."""
import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ARMADA = ROOT / 'scripts/armada'
BUNDLE = ARMADA / 'pinned-inputs/prism'
PLUGIN = 'usr/share/decky-plugins/armada-prism'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installer = load('installer', ARMADA / 'configure/install-pinned-armada.py')


class DeckyPrismTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'home'
        self.plugin = self.home / 'homebrew/plugins/armada-prism'
        self.env = dict(HOME=str(self.home), PATH=os.defpath, SteamAppId='123', STEAM_COMPAT_APP_ID='0')
        with zipfile.ZipFile(BUNDLE / 'payload.zip') as source:
            source.extractall(self.root)
        self.plugin.parent.mkdir(parents=True)
        (self.root / PLUGIN).rename(self.plugin)
        self.config = self.home / '.config/armada/prism.json'
        with patch.dict(os.environ, {**self.env, 'DECKY_USER_HOME': str(self.home)}):
            self.settings = load('armada_prism', self.plugin / 'py_modules/armada_prism.py')
            with patch.dict(sys.modules, armada_prism=self.settings):
                self.ffx = load('armada_ffx', self.plugin / 'py_modules/armada_ffx.py')
                with patch.dict(sys.modules, armada_ffx=self.ffx):
                    self.backend = load('backend', self.plugin / 'main.py').Plugin()
        self.ffx.SHIM = self.root / self.ffx.SHIM.relative_to('/')
        self.profile = dict(self.settings.DEFAULT, enabled=True, model='400k', sharpness=65, target='1080p')

    def test_pins_sources_models_and_assets(self):
        lock, files = installer.read_bundle(BUNDLE)
        self.assertEqual(len(files), 21)
        for name, expected in lock['provenance']['deckySourceSha256'].items():
            self.assertEqual(hashlib.sha256((BUNDLE / 'decky' / name).read_bytes()).hexdigest(), expected)
        for name, content in files.items():
            if name.startswith(PLUGIN + '/') and not name.endswith('dist/index.js'):
                self.assertEqual(content, (BUNDLE / 'decky' / name.removeprefix(PLUGIN + '/')).read_bytes())
        metadata = json.loads(files[PLUGIN + '/plugin.json'])
        self.assertEqual(metadata['flags'], [])
        self.assertEqual(metadata['armada']['launch']['wrapper'], 'launch')
        self.assertEqual(lock['files'][PLUGIN + '/launch']['mode'], 0o755)
        self.assertIn(metadata['name'].encode(), files[PLUGIN + '/dist/index.js'])
        self.assertEqual(self.ffx._digest(self.ffx.SHIM), self.ffx.DIGEST)
        for model, expected in [('400k', '5e4b1d6a020509dfd872a83ba76cddc86220f4801de5469dd372718021696d44'),
                                ('1m', '166833c7af5da3902a3bc0db08728dacc406eb93110974eaed312801e5292f58')]:
            data = files['usr/share/chromaos/prism/' + self.settings.MODELS[model]]
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected)
        layer = json.loads(files['usr/share/vulkan/implicit_layer.d/VkLayer_chroma_hud.json'])['layer']
        self.assertEqual(layer['enable_environment'], {'ARMADA_CHROMA_HUD': '1'})
        self.assertEqual(layer['disable_environment'], {'DISABLE_CHROMA_HUD': '1'})
        for path in ['usr/bin/prismd', 'etc/sudoers.d/chromaos-hud', 'usr/lib64/not-allowed.so']:
            self.assertNotIn(path, files)
            with self.assertRaises(ValueError):
                installer.safe_path(path)

    def test_dispatch(self):
        # Replace only the system prefixes, not launch logic.
        launcher = self.root / 'armada-prism'
        script = (ARMADA / 'anland/armada-prism.sh').read_text()
        script = script.replace('/' + PLUGIN, str(self.plugin)).replace('/usr/share/chromaos/', str(self.root) + '/usr/share/chromaos/')
        launcher.write_text(script)
        launcher.chmod(0o755)
        hook = self.plugin / 'launch'
        hook.write_text(hook.read_text().replace('/usr/bin/armada-prism', str(launcher)))
        hook.chmod(0o755)
        with zipfile.ZipFile(BUNDLE.parent / 'runtime/payload.zip') as runtime:
            runtime.extract('usr/lib/armada/armada_launch_plugins.py', self.root)
        dispatcher = self.root / 'dispatch'
        dispatcher.write_text(f'''#!/usr/bin/python3
import sys, os, json
sys.path.insert(0, {str(self.root / 'usr/lib/armada')!r})
import armada_launch_plugins as plugins
if not os.getuid():
    os.getuid = os.geteuid = lambda: 1001
plugins.exec_wrappers(sys.argv[0], sys.argv[1:])
assert sys.argv[1:] == ['space and $shell', '', '你好']
print(json.dumps(dict(os.environ)))
''')
        dispatcher.chmod(0o755)

        def run(**env):
            return json.loads(subprocess.check_output([dispatcher, 'space and $shell', '', '你好'], env={**self.env, **env}))

        self.assertNotIn('CHROMAPRISM', run())
        self.settings.save_profile('global', self.profile)
        env = run()
        self.assertEqual(env['CHROMAPRISM'], '1080p')
        self.assertEqual(env['CHROMAPRISM_SHARP'], '0.65')
        self.assertEqual(env['PRISM_NN_SR'], '1')
        self.assertTrue(env['PRISM_SR_MODEL'].endswith('multi_400k_fp16.bin'))
        self.assertNotIn('CHROMAPRISM_FG', env)
        self.assertNotIn('ARMADA_PRISM_AUTO', env)
        self.assertEqual(run(CHROMAPRISM='900p')['CHROMAPRISM'], '900p')
        self.settings.save_profile('123', self.settings.DEFAULT)
        self.assertNotIn('CHROMAPRISM', run())
        self.assertEqual(run(STEAM_COMPAT_APP_ID='321')['CHROMAPRISM'], '1080p')
        self.settings.save_profile('123', dict(self.profile, gpuOnly=True, model='off'))
        env = run()
        self.assertEqual(env['PRISM_NN_SR'], '0')
        self.assertEqual(env['PRISM_NPU'], '0')
        self.settings.save_profile('123', None)
        self.assertEqual(run()['PRISM_NN_SR'], '1')
        (self.root / 'usr/share/chromaos/prism' / self.settings.MODELS['400k']).unlink()
        self.assertNotEqual(run().get('PRISM_NN_SR'), '1')
        self.config.write_text('{broken')
        self.assertNotIn('CHROMAPRISM', run())
        self.settings.CONFIG.unlink()
        self.settings.save_profile('global', self.profile)
        disabled = self.home / 'homebrew/settings/loader.json'
        disabled.parent.mkdir()
        disabled.write_text(json.dumps({'disabled_plugins': ['Armada PRISM']}))
        self.assertNotIn('CHROMAPRISM', run())

    def test_profile_rpc(self):
        async def check():
            await self.backend._main()
            self.assertEqual((await self.backend.get_state())['profiles'], {})
            await self.backend.save_profile('123', self.profile)
            for key, update in [('global', {'target': '$(false)'}), ('../abc', {}), ('123', {'model': '/tmp/other'}),
                                ('123', {'enabled': 1}), ('123', {'sharpness': 101}), ('123', {'extra': 1})]:
                with self.assertRaises(ValueError):
                    await self.backend.save_profile(key, {**self.profile, **update})
            self.assertEqual((await self.backend.get_state())['profiles'], {'123': self.profile})
            self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
            await self.backend._unload()
        asyncio.run(check())

    def test_bridge_roundtrip_and_conflicts(self):
        apps = self.ffx.STEAM / 'steamapps'
        game = apps / 'common/A Game/bin'
        game.mkdir(parents=True)
        (apps / 'appmanifest_123.acf').write_text('"appid" "123"\n"installdir" "A Game"\n')
        dst = game / self.ffx.DLL
        backup = game / (self.ffx.DLL + '.orig')
        original = b'MZtest game DLL'
        self.assertEqual(self.ffx.bridge('123', 'install'), 'missing')
        dst.write_bytes(original)
        self.assertEqual(self.ffx.bridge('123', 'install'), 'installed')
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(dst.read_bytes(), self.ffx.SHIM.read_bytes())
        with self.assertRaises(ValueError):
            self.ffx.bridge('123', 'install')
        self.assertEqual(self.ffx.bridge('123', 'restore'), 'original')
        self.assertEqual(dst.read_bytes(), original)
        self.assertFalse(backup.exists())
        backup.write_bytes(b'MZprevious')
        with self.assertRaises(ValueError):
            self.ffx.bridge('123', 'install')
        self.assertEqual(backup.read_bytes(), b'MZprevious')
        backup.unlink()
        dst.unlink()
        dst.symlink_to(self.ffx.SHIM)
        with self.assertRaises(ValueError):
            self.ffx.bridge('123', 'install')
        with self.assertRaises(ValueError):
            self.ffx.bridge('../foo', 'install')

    def test_panel_state_survives_remount(self):
        """Decky remounts the QAM panel on every open: the chosen scope and the
        freshly toggled switch must not fall back to global/off."""
        source = (BUNDLE / 'decky/src/index.tsx').read_text()
        shipped = (self.plugin / 'dist/index.js').read_text()

        def js(text):
            return ''.join(f'\\u{ord(c):04X}' for c in text if ord(c) > 127) or text

        for text in (source, shipped):
            # Remount wipes component state, so scope/chosen/cache live at module level.
            self.assertRegex(text, r"(?m)^let scope = 'global';")
            self.assertRegex(text, r"(?m)^let chosen = false;")
            self.assertIn('let cache', text)
            self.assertIn('v in values', text)
            self.assertIn("typeof item === 'object' ? item.data : item", text)
            self.assertIn('setTimeout', text)
            self.assertIn('clearTimeout', text)
        # The dropdown hands over an option object (or a bare value) - never jump to global.
        self.assertNotIn('保存修改', source)
        self.assertNotIn('放弃修改', source)
        self.assertNotIn('draft', source.lower())
        self.assertIn(js('配置范围'), shipped)
        self.assertIn(js('启用 PRISM'), shipped)
        self.assertNotIn(js('保存修改'), shipped)
        # Every control writes through while the panel is still mounted.
        self.assertEqual(source.count('save({'), 4)
        self.assertEqual(shipped.count("'save_profile'"), 3)
        self.assertIn('已保存 · 下次启动游戏生效', shipped)
        self.assertIn('sharp ?? base.sharpness', shipped)