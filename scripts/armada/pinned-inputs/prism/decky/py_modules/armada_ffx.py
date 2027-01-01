"""Manage the pinned Track B bridge, never an arbitrary path supplied by a client."""
import hashlib
import os
from pathlib import Path
import shutil
import stat
import tempfile

from armada_prism import HOME, game_id

STEAM = HOME / '.local/share/Steam'
DLL = 'amd_fidelityfx_framegeneration_dx12.dll'
SHIM = Path('/usr/share/chromaos/prism-ffx') / DLL
DIGEST = 'b0739bf01ee7dfd2c81b405450d59592e90ce4ae2ac1db503f8972b2c3bf19a8'


def _fields(path):
    try:
        if path.is_symlink() or not path.is_file():
            return
        with path.open(encoding='utf-8', errors='replace') as file:
            for line in file.read(1024 * 1024).splitlines():
                parts = line.strip().split('"')
                if len(parts) >= 4:
                    yield parts[1], parts[3]
    except OSError:
        return


def _installed():
    libraries = {STEAM.resolve()}
    for sub in ('steamapps', 'config'):
        for key, path in _fields(STEAM / sub / 'libraryfolders.vdf'):
            if key == 'path' and Path(path).is_absolute() and '..' not in Path(path).parts:
                libraries.add(Path(path).resolve())
    for library in sorted(libraries):
        apps = library / 'steamapps'
        for acf in apps.glob('appmanifest_*.acf'):
            data = dict(_fields(acf))
            appid, name = data.get('appid'), data.get('installdir', '')
            if not game_id(appid) or acf.name != f'appmanifest_{appid}.acf':
                continue
            if not name or name in ('.', '..') or '/' in name or '\x00' in name:
                continue
            yield appid, data.get('name') or name, apps / 'common' / name


def games():
    return {key: label for key, label, _ in _installed()}


def _target(appid):
    if not game_id(appid):
        raise ValueError('无效的 Steam AppID')
    roots = {root for key, _, root in _installed() if key == appid}
    if len(roots) != 1:
        return None
    root = roots.pop()
    if not root.is_dir() or root.resolve() != root:
        return None
    match = None
    for folder, _, files in os.walk(root, followlinks=False):
        if DLL in files:
            if match:
                raise ValueError('多份 FFX DLL，请手动选择游戏目录')
            match = Path(folder) / DLL
    return match


def _digest(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 128 * 1024**2:
        raise ValueError('非独立常规 DLL 文件')
    with path.open('rb') as file:
        if file.read(2) != b'MZ':
            raise ValueError('不是有效的 Windows DLL')
        file.seek(0)
        return hashlib.file_digest(file, 'sha256').hexdigest()


def bridge(appid, action):
    if action not in ('status', 'install', 'restore'):
        raise ValueError('无效操作')
    dst = _target(appid)
    if dst is None:
        return 'missing'
    backup = dst.with_name(DLL + '.orig')
    current = _digest(dst)
    has_backup = os.path.lexists(backup)
    if current == DIGEST and has_backup and _digest(backup) != DIGEST:
        state = 'installed'
    elif current != DIGEST and not has_backup:
        state = 'original'
    else:
        state = 'conflict'
    if action == 'status':
        return state
    if action == 'restore' and state == 'installed':
        os.replace(backup, dst)
        return 'original'
    if action != 'install' or state != 'original' or _digest(SHIM) != DIGEST:
        raise ValueError('DLL 或备份已变动，未修改游戏')
    # Same .orig convention as chromaos-prism-ffx, but never overwrite a
    # pre-existing backup, and replace only after both copies are verified.
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix='.prism-') as staging:
        staged = Path(staging) / DLL
        shutil.copy2(SHIM, staged)
        if _digest(staged) != DIGEST:
            raise ValueError('FFX 文件校验失败')
        with dst.open('rb') as src, backup.open('xb') as saved:
            try:
                shutil.copyfileobj(src, saved)
                saved.flush()
                os.fsync(saved.fileno())
                shutil.copystat(dst, backup)
                if _digest(backup) != current or _digest(dst) != current:
                    raise ValueError('原文件已变动')
                os.replace(staged, dst)
            except Exception:
                backup.unlink(missing_ok=True)
                raise
    return 'installed'
