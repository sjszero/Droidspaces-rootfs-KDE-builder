#!/usr/bin/env python3
"""Apply the version-bound Anland port without a remote unpublished commit."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
MARKER = 'armada-gamescope-3.17.0-port-v1'
HERE = Path(__file__).resolve().parent
def digest(data):
    return hashlib.sha256(data).hexdigest()
def apply(root):
    root = Path(root).resolve()
    lock = json.loads((HERE / 'lock.json').read_text())
    patch = HERE / 'anland-port.patch'
    if digest(patch.read_bytes()) != lock['patch_sha256']:
        raise ValueError('bundled Anland patch hash mismatch')
    revision = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != lock['base_revision']:
        raise ValueError('unexpected Anland revision: ' + revision)
    states = []
    for name, expected in lock['files'].items():
        file = root / name
        if file.is_symlink() or not file.is_file():
            raise ValueError('missing or unsafe port file: ' + name)
        actual = digest(file.read_bytes())
        if actual == expected['after']:
            states.append('after')
        elif actual == expected['before']:
            states.append('before')
        else:
            raise ValueError('local edit or unknown base; refusing overwrite: ' + name)
    if all(s == 'after' for s in states):
        print(MARKER + ': already patched')
        return
    if not all(s == 'before' for s in states):
        raise ValueError('mixed base/ported files; refusing partial application')
    args = ['git', '-C', str(root), 'apply', '--whitespace=nowarn']
    subprocess.run(args + ['--check', str(patch)], check=True)
    subprocess.run(args + [str(patch)], check=True)
    for name, expected in lock['files'].items():
        if digest((root / name).read_bytes()) != expected['after']:
            raise ValueError('post-application hash mismatch: ' + name)
    print(MARKER + ': applied and verified')
if __name__ == '__main__':
    try:
        apply(sys.argv[1])
    except (ValueError, OSError, subprocess.SubprocessError, IndexError) as error:
        print('gamescope-port: ' + str(error), file=sys.stderr)
        sys.exit(1)
