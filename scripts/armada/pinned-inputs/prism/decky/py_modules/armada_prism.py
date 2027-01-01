"""Profile format shared by the unprivileged Decky backend and armada-prism."""
import json
import os
from pathlib import Path
import re
import tempfile

HOME = Path(os.environ.get('DECKY_USER_HOME') or Path.home())
CONFIG = HOME / '.config/armada/prism.json'
MODELS = {
    'k1': 'prism_k1_flash_fp16.bin',
    '400k': 'prism_dlss5_multi_400k_fp16.bin',
    '1m': 'prism_dlss5_multi_1m_fp16.bin',
}
TARGETS = ('inplace', '900p', '1080p', '1440p', '1920x1200', '2560x1600', '2400x1080')
DEFAULT = {'enabled': False, 'target': 'inplace', 'model': 'off', 'sharpness': 45, 'gpuOnly': False}


def game_id(value):
    return isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,19}', value) is not None


def validate(key, profile):
    if key != 'global' and not game_id(key):
        raise ValueError('无效的 Steam AppID')
    if not (isinstance(profile, dict) and profile.keys() == DEFAULT.keys()
            and type(profile['enabled']) is bool and type(profile['gpuOnly']) is bool
            and profile['target'] in TARGETS and profile['model'] in ('off', *MODELS)
            and type(profile['sharpness']) is int and 0 <= profile['sharpness'] <= 100):
        raise ValueError('PRISM 配置格式不正确')


def read_profiles():
    try:
        with CONFIG.open('rb') as stream:
            raw = stream.read(1024 * 1024 + 1)
    except FileNotFoundError:
        return {}
    if len(raw) > 1024 * 1024:
        raise ValueError('配置文件过大')
    profiles = json.loads(raw)
    if not isinstance(profiles, dict):
        raise ValueError('配置文件格式不正确')
    for key, profile in profiles.items():
        validate(key, profile)
    return profiles


def save_profile(key, profile):
    validate(key, DEFAULT if profile is None else profile)
    profiles = read_profiles()
    if profile is None:
        profiles.pop(key, None)
    else:
        profiles[key] = profile
    raw = (json.dumps(profiles, sort_keys=True) + '\n').encode()
    if len(raw) > 1024 * 1024:
        raise ValueError('配置文件过大')
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(raw)
            stream.close()
            os.replace(tmp, CONFIG)
        finally:
            tmp.unlink(missing_ok=True)
    return profiles


def launch_settings():
    # Match armada-game-launch, including shortcuts with STEAM_COMPAT_APP_ID=0.
    ids = (os.environ.get(k, '').strip() for k in ('STEAM_COMPAT_APP_ID', 'SteamAppId', 'SteamGameId'))
    appid = next((v for v in ids if game_id(v)), None)
    profiles = read_profiles()
    p = profiles.get(appid, profiles.get('global'))
    if p is None:
        return 'unset'
    if not p['enabled']:
        return 'disabled'
    # Only emit fixed tokens and bounded numbers. The launcher never evals JSON.
    return f"{p['target']} {MODELS.get(p['model'], '-')} {p['sharpness']/100:.2f} {int(p['gpuOnly'])}"


if __name__ == '__main__':
    try:
        print(launch_settings())
    except (OSError, ValueError, RecursionError):
        print('unset')
