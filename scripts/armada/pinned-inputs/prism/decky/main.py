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

    async def get_service(self):
        return await asyncio.to_thread(profiles.service_status)
    async def get_state(self):
        model_dir = Path('/usr/share/chromaos/prism')
        service = await self.get_service()
        return {
            'profiles': profiles.read_profiles(), 'defaults': profiles.DEFAULT,
            'games': await asyncio.to_thread(ffx.games), 'targets': profiles.TARGETS,
            'models': [k for k, name in profiles.MODELS.items() if (model_dir / name).is_file()],
            'service': service, 'socket': service['status'] == 'available',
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
