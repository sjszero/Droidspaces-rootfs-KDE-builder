#!/usr/bin/env python3
"""Seed the pinned Droidspaces Armada Compat release for Decky's first boot sync."""

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import stat
import tempfile
import time
from urllib.request import Request, urlopen
import zipfile

VERSION = '0.0.1'
ASSET = 'armada-compat-ds.zip'
SHA256 = 'f9b082982be5e3abd46ae56e6e4aad711bc1ab2106f4a11401fa07bdc402c26c'
RELEASE_BASE_URL = 'https://github.com/sjszero/armada-compat/releases/download'


def download(base_url):
    url = f'{base_url.rstrip("/")}/v{VERSION}/{ASSET}'
    for attempt in range(3):
        try:
            request = Request(url, headers={'User-Agent': 'Droidspaces-ArmadaOS-builder'})
            with urlopen(request, timeout=30) as response:
                return response.read(8 * 1024 * 1024 + 1)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1)


def read_payload(content):
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError(f'{ASSET}: SHA256 mismatch; refusing installation')
    files = {}
    with zipfile.ZipFile(BytesIO(content)) as bundle:
        for member in bundle.infolist():
            path = PurePosixPath(member.filename)
            if (path.is_absolute() or len(path.parts) < 2
                    or path.parts[0] != 'armada-compat' or '..' in path.parts
                    or str(path) != member.filename.rstrip('/')):
                raise ValueError(f'unsafe ZIP path: {member.filename}')
            if member.is_dir():
                continue
            mode = stat.S_IFMT(member.external_attr >> 16)
            if mode not in (0, stat.S_IFREG):
                raise ValueError(f'non-regular ZIP member: {member.filename}')
            relative = str(PurePosixPath(*path.parts[1:]))
            if relative in files:
                raise ValueError(f'duplicate ZIP member: {relative}')
            files[relative] = bundle.read(member)
    required = {'main.py', 'plugin.json', 'package.json', 'dist/index.js',
                'py_modules/armada_compat/__init__.py', 'build-manifest.json'}
    if not required <= files.keys():
        raise ValueError('incomplete Armada Compat plugin')
    package = json.loads(files['package.json'])
    if package.get('name') != 'armada-compat' or package.get('version') != VERSION:
        raise ValueError('unexpected Armada Compat package identity/version')
    manifest = json.loads(files['build-manifest.json'])['files']
    if set(manifest) != files.keys() - {'build-manifest.json'}:
        raise ValueError('build manifest does not cover the complete plugin')
    for name, digest in manifest.items():
        if hashlib.sha256(files[name]).hexdigest() != digest:
            raise ValueError(f'build manifest checksum mismatch: {name}')
    return files


def installed_files(target):
    if target.is_symlink() or not target.is_dir():
        raise ValueError(f'{target}: existing plugin is not a regular directory')
    files = {}
    for path in target.rglob('*'):
        if path.is_symlink():
            raise ValueError(f'{path}: existing plugin contains a symbolic link')
        if path.is_file():
            files[path.relative_to(target).as_posix()] = path.read_bytes()
        elif not path.is_dir():
            raise ValueError(f'{path}: existing plugin contains a special file')
    return files


def install(root=Path('/'), archive=None, base_url=RELEASE_BASE_URL):
    content = Path(archive).read_bytes() if archive is not None else download(base_url)
    files = read_payload(content)
    parent = Path(root) / 'usr/share/decky-plugins'
    if parent.is_symlink():
        raise ValueError(f'{parent}: plugin seed directory must not be a symbolic link')
    parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    target = parent / 'armada-compat'
    if target.exists() or target.is_symlink():
        if installed_files(target) != files:
            raise FileExistsError(f'{target}: existing plugin differs; refusing overwrite')
        print(f'armada: Armada Compat {VERSION} (Droidspaces) already installed at {target}')
        return target
    with tempfile.TemporaryDirectory(prefix='.armada-compat-', dir=parent) as temporary:
        stage = Path(temporary) / 'armada-compat'
        stage.mkdir(mode=0o755)
        for name, data in files.items():
            destination = stage / name
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            destination.write_bytes(data)
            destination.chmod(0o644)
        for directory in stage.rglob('*'):
            if directory.is_dir():
                directory.chmod(0o755)
        stage.chmod(0o755)
        if installed_files(stage) != files:
            raise RuntimeError('staged plugin verification failed')
        stage.rename(target)
    print(f'armada: Armada Compat {VERSION} (Droidspaces) installed at {target}; SHA256={SHA256}')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('/'))
    parser.add_argument('--archive', type=Path, help='use a cached ZIP; the pinned SHA256 is still required')
    parser.add_argument('--base-url', default=RELEASE_BASE_URL, help='Release download base URL or mirror')
    args = parser.parse_args()
    try:
        install(args.root, args.archive, args.base_url)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        raise SystemExit(f'armada-compat: {error}') from error
