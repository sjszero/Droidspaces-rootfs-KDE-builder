"""Profile format shared by the unprivileged Decky backend and armada-prism."""
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time

HOME = Path(os.environ.get('DECKY_USER_HOME') or Path.home())
CONFIG = HOME / '.config/armada/prism.json'
MODELS = {
    'k1': 'prism_k1_flash_fp16.bin',
    '400k': 'prism_dlss5_multi_400k_fp16.bin',
    '1m': 'prism_dlss5_multi_1m_fp16.bin',
}
TARGETS = ('inplace', '900p', '1080p', '1440p', '1920x1200', '2560x1600', '2400x1080')
DEFAULT = {'enabled': False, 'target': 'inplace', 'model': 'off', 'sharpness': 45, 'gpuOnly': False}


# PING is read-only: no flow workload, settings changes, or daemon restart.
SOCKETS = ('/run/anland-prism/prismd.sock', '/run/prismd.sock')
WIRE = struct.Struct('<6I')
MAGIC = 0x5052534D
PROBE_TIMEOUT = 0.5
SERVICE_STATES = ('available', 'permission_denied', 'timeout', 'protocol_error', 'unavailable')

def probe_service():
    """Probe from this process only; never delegate recursively."""
    best = {'status': 'unavailable', 'path': None, 'via': 'plugin'}
    for path in SOCKETS:
        try:
            deadline = time.monotonic() + PROBE_TIMEOUT
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
                stream.settimeout(PROBE_TIMEOUT)
                stream.connect(path)
                stream.sendall(WIRE.pack(MAGIC, 1, 0, 0, 0, 0))
                header = bytearray()
                while len(header) < WIRE.size:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError('PRISM PING deadline')
                    stream.settimeout(remaining)
                    chunk = stream.recv(WIRE.size - len(header))
                    if not chunk:
                        raise ValueError('short PRISM response')
                    header.extend(chunk)
            magic, status, _, _, mv_bytes, conf_bytes = WIRE.unpack(header)
            if magic != MAGIC or status != 0 or mv_bytes != 0 or conf_bytes != 0:
                raise ValueError('invalid PRISM PING response')
            return {'status': 'available', 'path': path, 'via': 'plugin'}
        except PermissionError:
            status = 'permission_denied'
        except TimeoutError:
            status = 'timeout'
        except OSError:
            status = 'unavailable'
        except ValueError:
            status = 'protocol_error'
        if SERVICE_STATES.index(status) < SERVICE_STATES.index(best['status']):
            best = {'status': status, 'path': path, 'via': 'plugin'}
    return best

def service_status():
    result = probe_service()
    if result['status'] != 'permission_denied' or os.geteuid() == 0:
        return result
    # Decky drops supplementary groups. A foreground, bounded user service has
    # the same credentials as game launches, including droidspaces-gpu. No sudo,
    # root helper, group mutation, or socket chmod is needed.
    runtime = f'/run/user/{os.getuid()}'
    env = {'PATH': os.defpath, 'LANG': 'C.UTF-8', 'XDG_RUNTIME_DIR': runtime,
           'DBUS_SESSION_BUS_ADDRESS': f'unix:path={runtime}/bus'}
    try:
        completed = subprocess.run([
            '/usr/bin/systemd-run', '--user', '--quiet', '--wait', '--pipe', '--collect',
            '--service-type=exec', '--property=RuntimeMaxSec=3s',
            '/usr/bin/python3', '-I', str(Path(__file__).resolve()), '--probe-service',
        ], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=4,
            check=True)
        session = json.loads(completed.stdout)
        if (isinstance(session, dict) and set(session) == {'status', 'path', 'via'}
                and session['status'] in SERVICE_STATES
                and (session['path'] is None or session['path'] in SOCKETS)
                and (session['status'] != 'available' or session['path'] in SOCKETS)):
            return {**session, 'via': 'session'}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    # Failure to inspect the user session is UNKNOWN, not proof of GPU fallback.
    return result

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
    if sys.argv[1:] == ['--probe-service']:
        print(json.dumps(probe_service()))
    else:
        try:
            print(launch_settings())
        except (OSError, ValueError, RecursionError):
            print('unset')
