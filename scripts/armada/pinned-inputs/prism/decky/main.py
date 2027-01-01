"""Armada PRISM: never run as root or modify a game from a launch hook."""
import asyncio
import os
from pathlib import Path

import armada_ffx as ffx
import armada_prism as profiles


class Plugin:
    async def _main(self):
        self._lock = asyncio.Lock()

    async def _unload(self):
        pass

    async def get_state(self):
        model_dir = Path('/usr/share/chromaos/prism')
        return {
            'profiles': profiles.read_profiles(), 'defaults': profiles.DEFAULT,
            'games': await asyncio.to_thread(ffx.games), 'targets': profiles.TARGETS,
            'models': [k for k, name in profiles.MODELS.items() if (model_dir / name).is_file()],
            'socket': any(Path(p).is_socket() for p in ('/run/anland-prism/prismd.sock', '/run/prismd.sock')),
            'auto': Path('/usr/lib/armada/armada_launch_plugins.py').is_file(),
            'ffx': ffx.SHIM.is_file(),
        }

    async def save_profile(self, key, profile):
        async with self._lock:
            return profiles.save_profile(key, profile)

    async def bridge(self, appid, action):
        if os.geteuid() == 0:
            raise PermissionError('请以普通用户运行 PRISM')
        async with self._lock:
            return await asyncio.to_thread(ffx.bridge, appid, action)
