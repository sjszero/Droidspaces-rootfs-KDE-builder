#!/usr/bin/env python3
"""Install isolated ADVK; preserve container EGL/Gallium and legacy ChromaVK."""
import argparse
import json
import os
from pathlib import Path
import tempfile

def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + chr(10)).encode()

def install(stage, root, select_default=False):
    stage, root = Path(stage), Path(root)
    source = stage / 'usr/lib64/libvulkan_advk.so'
    binary = source.read_bytes()
    # Fail before touching any installed files, including on the wrong architecture.
    if binary[:6] != b'\x7fELF\x02\x01' or binary[18:20] != b'\xb7\x00':
        raise ValueError('ADVK is not a little-endian AArch64 ELF64 library')
    if b'/dev/kgsl-3d0' not in binary:
        raise ValueError('ADVK build does not contain the KGSL device path')
    icd = json.loads((stage / 'usr/share/vulkan/icd.d/advk_icd.aarch64.json').read_text())
    if icd.get('file_format_version') != '1.0.1' or not icd.get('ICD', {}).get('api_version'):
        raise ValueError('invalid generated ADVK ICD')
    icd['ICD']['library_path'] = '/usr/lib64/libvulkan_advk.so'
    legacy = root / 'usr/lib64/libvulkan_chromavk.so'
    if not legacy.is_file():
        raise ValueError('legacy ChromaVK fallback is missing')
    chroma = json.loads(json.dumps(icd))
    chroma['ICD']['library_path'] = '/usr/lib64/libvulkan_chromavk.so'
    # Legacy API metadata comes from the existing manifest, never from ADVK.
    fallback = root / 'usr/share/armada/vulkan/chromavk_icd.aarch64.json'
    if fallback.exists():
        chroma = json.loads(fallback.read_text())
        if chroma.get('ICD', {}).get('library_path') != '/usr/lib64/libvulkan_chromavk.so':
            raise ValueError('unexpected legacy fallback ICD')
    else:
        old = json.loads((root / 'usr/share/vulkan/icd.d/freedreno_icd.aarch64.json').read_text())
        if old.get('ICD', {}).get('library_path') != '/usr/lib64/libvulkan_freedreno.so':
            raise ValueError('unknown pre-ADVK default ICD; refusing to replace it')
        chroma = old
        chroma['ICD']['library_path'] = '/usr/lib64/libvulkan_chromavk.so'
    changes = [
        ('usr/lib64/libvulkan_advk.so', binary, 0o755),
        ('usr/share/armada/vulkan/advk_icd.aarch64.json', encode(icd), 0o644),
        ('usr/share/armada/vulkan/chromavk_icd.aarch64.json', encode(chroma), 0o644),
    ]
    if select_default:
        changes.append(('usr/share/vulkan/icd.d/freedreno_icd.aarch64.json', encode(icd), 0o644))
    for name, _, _ in changes:
        if (root / name).is_symlink():
            raise ValueError('refusing symlink destination: ' + name)
    for name, data, mode in changes:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        # Replace rather than truncate a library that may already be mapped.
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(data)
        try:
            temp.chmod(mode)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    print('ADVK_INSTALL_OK default=' + str(select_default) + ' legacy=explicit EGL/Gallium=unchanged')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path, required=True)
    parser.add_argument('--root', type=Path, default=Path('/'))
    parser.add_argument('--select-default', action='store_true')
    args = parser.parse_args()
    try:
        install(args.stage, args.root, args.select_default)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, str(error) + chr(10))
