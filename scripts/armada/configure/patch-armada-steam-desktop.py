#!/usr/bin/env python3
"""Backport Freedom a75d1d1a's ARM Steam XRandR fix without replacing the launcher."""

import argparse
from pathlib import Path
import sys

MARKER = 'steam_xrandr=/usr/lib64/libXrandr.so.2'
ANCHOR = 'touch "${steam_root}/.cef-enable-remote-debugging"\n'
BLOCK = """# Steam's ARM client needs libXrandr loaded before output-change callbacks.
# Keep inherited preloads; this also covers desktop launches outside Anland.
steam_xrandr=/usr/lib64/libXrandr.so.2
if [[ -f "${steam_xrandr}" ]]; then
    export LD_PRELOAD="${steam_xrandr}${LD_PRELOAD:+:${LD_PRELOAD}}"
fi

"""


def patch(root):
    path = Path(root) / 'usr/libexec/armada/launch-steam'
    text = path.read_text(encoding='utf-8')
    upstream = (MARKER + '\nif [[ -f "${steam_xrandr}" ]]; then\n'
                '    export LD_PRELOAD="${steam_xrandr}${LD_PRELOAD:+:${LD_PRELOAD}}"\nfi')
    if text.count(MARKER) == 1 and text.count(upstream) == 1:
        print(f'{path}: XRandR preload already present')
        return
    if MARKER in text or text.count(ANCHOR) != 1:
        raise ValueError(f'{path}: expected one Steam debug marker and no partial XRandR fix')
    text = text.replace(ANCHOR, BLOCK + ANCHOR, 1)
    path.write_text(text, encoding='utf-8')
    print(f'{path}: ARM Steam XRandR preload installed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('/'))
    args = parser.parse_args()
    try:
        patch(args.root)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
