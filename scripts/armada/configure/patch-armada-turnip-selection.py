#!/usr/bin/env python3
"""Repair per-user Turnip discovery and session-default driver precedence."""
import argparse
from pathlib import Path

HOME_MARKER = '# Armada container: scan the account configured for Decky.'
HOME_OLD = 'USER_HOME = Path("/var/home/armada")'
HOME_NEW = (HOME_MARKER + '\n'
            'USER_HOME = Path(os.environ.get("DECKY_USER_HOME", "/var/home/armada"))')
LAUNCH_MARKER = '    # Armada container: the session stock ICD is a default, not a game override.'
GUARD_OLD = '''    if any(key in os.environ for key in VK_DRIVER_ENV):
        return
'''
GUARD_NEW = LAUNCH_MARKER + '''
    explicit_env = settings.get("env")
    if isinstance(explicit_env, dict) and any(key in explicit_env for key in VK_DRIVER_ENV):
        return
    stock_icd = "/usr/share/vulkan/icd.d/freedreno_icd.aarch64.json"
    if any(key in os.environ and os.environ[key] != stock_icd for key in VK_DRIVER_ENV):
        return
'''


def render(text, marker, old, new, path):
    if marker in text:
        if text.count(marker) != 1 or text.count(new) != 1:
            raise ValueError(f'{path}: incomplete or duplicate Turnip patch')
        compile(text, str(path), 'exec')
        return text
    if text.count(old) != 1:
        raise ValueError(f'{path}: expected 1 Turnip anchor, found {text.count(old)}')
    result = text.replace(old, new, 1)
    compile(result, str(path), 'exec')
    return result


def patch(tweaks, launcher):
    # Validate both files before writing either: upstream changes must fail the build.
    changes = []
    for path, marker, old, new in (
        (tweaks, HOME_MARKER, HOME_OLD, HOME_NEW),
        (launcher, LAUNCH_MARKER, GUARD_OLD, GUARD_NEW),
    ):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'{path}: expected a regular file')
        source = path.read_text(encoding='utf-8')
        changes.append((path, source, render(source, marker, old, new, path)))
    for path, source, result in changes:
        if source == result:
            print(f'{path}: already patched')
        else:
            path.write_text(result, encoding='utf-8')
            print(f'{path}: Turnip selection patched')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tweaks', type=Path, default=Path(
        '/usr/share/decky-plugins/armada-control/py_modules/armada_control/tweaks.py'))
    parser.add_argument('--launcher', type=Path,
                        default=Path('/usr/libexec/armada/armada-game-launch'))
    args = parser.parse_args()
    try:
        patch(args.tweaks, args.launcher)
    except (OSError, ValueError, SyntaxError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
