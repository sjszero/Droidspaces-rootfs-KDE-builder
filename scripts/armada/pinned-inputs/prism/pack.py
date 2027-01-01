"""Build the offline PRISM input. Only refresh assets from checksum-pinned RPMs."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import stat
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
PLUGIN = 'usr/share/decky-plugins/armada-prism'
FILES = ('main.py', 'package.json', 'plugin.json', 'dist/index.js', 'launch',
         'py_modules/armada_prism.py', 'py_modules/armada_ffx.py')
SOURCE = ('package-lock.json', 'src/index.tsx', 'rollup.config.js', 'tsconfig.json')
RPM_URL = 'https://repo.code002.xyz/rpm/45/aarch64/'
RPMS = {
    'chromaos-prism-1.1.0-1.chromaos.fc45.aarch64.rpm': (
        'be468d4c2bf5d7d8881b6c8080c4c65e19aaa015c77e37536e0df92d6e15fdc9', (
            'usr/share/chromaos/prism/prism_k1_flash_fp16.bin',
            'usr/share/chromaos/prism/prism_dlss5_multi_400k_fp16.bin',
            'usr/share/chromaos/prism/prism_dlss5_multi_1m_fp16.bin',
            'usr/share/doc/chromaos-prism/README.md',
        )),
    'chromaos-prism-ffx-1.0.0-1.chromaos.fc45.noarch.rpm': (
        'e15aa01c358ede105a216025721bbc83a1dfd03e0f443af723653f5fca4ea1ee', (
            'usr/bin/chromaos-prism-ffx',
            'usr/share/chromaos/prism-ffx/amd_fidelityfx_framegeneration_dx12.dll',
            'usr/share/chromaos/prism-ffx/src/Makefile',
            'usr/share/chromaos/prism-ffx/src/prism_ffx_fg.cpp',
            'usr/share/chromaos/prism-ffx/src/prism_ffx_fg.def',
        )),
    'chromaos-hud-1.1.0-2.chromaos.fc45.aarch64.rpm': (
        'ad3655a26652d39b37936ef7229b71b854300936763bee06f3aedd0a318438aa', (
            'usr/bin/chroma-hud',
            'usr/lib64/chromaos-hud/libVkLayer_chroma_hud.so',
            'usr/share/applications/chromaos-hud.desktop',
            'usr/share/chromaos-hud/chroma_hud.py',
            'usr/share/vulkan/implicit_layer.d/VkLayer_chroma_hud.json',
        )),
}


def digest(data):
    return sha256(data).hexdigest()


def rpm_assets(directory):
    for rpm, (checksum, paths) in RPMS.items():
        content = (directory / rpm).read_bytes()
        if digest(content) != checksum:
            raise ValueError(f'RPM SHA256 mismatch: {rpm}')
        archive = subprocess.check_output(['rpm2cpio'], input=content)
        for name in paths:
            data = subprocess.check_output(['cpio', '-i', '--quiet', '--to-stdout', './' + name], input=archive)
            if not data:
                raise ValueError(f'empty or missing RPM member: {name}')
            if name.endswith('VkLayer_chroma_hud.json'):
                # Do not load this FC45 collector in gamescope or the desktop.
                layer = json.loads(data)
                layer['layer']['enable_environment'] = {'ARMADA_CHROMA_HUD': '1'}
                data = (json.dumps(layer, indent=2) + '\n').encode()
            yield name, data


def cached_assets():
    lock = json.loads((HERE / 'lock.json').read_text())
    data = (HERE / 'payload.zip').read_bytes()
    if digest(data) != lock['archiveSha256']:
        raise ValueError('pinned PRISM archive changed')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for rpm, (checksum, paths) in RPMS.items():
            if lock['provenance']['rpmSha256'][rpm] != checksum:
                raise ValueError('RPM pin changed; rebuild with --rpm-dir')
            for name in paths:
                content = archive.read(name)
                if digest(content) != lock['files'][name]['sha256']:
                    raise ValueError(f'asset changed: {name}')
                yield name, content


def pack(directory):
    decky = HERE / 'decky'
    files = dict(rpm_assets(directory) if directory else cached_assets())
    for name in FILES:
        files[f'{PLUGIN}/{name}'] = (decky / name).read_bytes()
    provenance = {
        'repository': RPM_URL, 'rpmSha256': {r: pair[0] for r, pair in RPMS.items()},
        'deckySourceSha256': {p: digest((decky / p).read_bytes()) for p in SOURCE},
        'state': 'Three PRSN models; FFX Track B shim; per-game HUD. No V79 daemon, sudoers or DDR helper.',
    }
    entries = {}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as archive:
        for path, data in sorted(files.items()):
            mode = 0o755 if path.startswith('usr/bin/') or path == PLUGIN + '/launch' else 0o644
            member = zipfile.ZipInfo(path)
            member.create_system = 3
            member.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(member, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            entries[path] = {'mode': mode, 'sha256': digest(data)}
    lock = dict(schema=1, name='prism', archive='payload.zip', archiveSha256=digest(buf.getvalue()),
                files=entries, provenance=provenance, replaceDirectories=[PLUGIN])
    (HERE / 'payload.zip').write_bytes(buf.getvalue())
    (HERE / 'lock.json').write_text(json.dumps(lock, sort_keys=True, indent=2) + '\n')
    print(f"PRISM: {len(files)} files, {lock['archiveSha256']}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rpm-dir', type=Path)
    pack(parser.parse_args().rpm_dir)
