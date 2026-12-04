#!/usr/bin/env python3
"""Bind the Armada session socket to ARMADA_SESSION_USER's primary group."""
from pathlib import Path
import ast
import sys

MARKER = "# Droidspaces: authorize the configured session account."
EDITS = (
    ('    session = bind_socket(SESSION_SOCKET, 0o660, group="armada")\n',
     '    ' + MARKER + '\n'
     '    session_user = pwd.getpwnam(os.environ.get("ARMADA_SESSION_USER", "armada"))\n'
     '    session_group = grp.getgrgid(session_user.pw_gid).gr_name\n'
     '    session = bind_socket(SESSION_SOCKET, 0o660, group=session_group)\n'),
    ('    if uid == 0:\n        raise ValueError("session socket is for the session user")\n',
     '    session_uid = pwd.getpwnam(os.environ.get("ARMADA_SESSION_USER", "armada")).pw_uid\n'
     '    if uid == 0 or uid != session_uid:\n'
     '        raise ValueError("session socket is for the session user")\n'),
)

def main(argv):
    if len(argv) != 2:
        print("usage: patch-armada-session-socket.py <armada-control>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    text = path.read_text(encoding="utf-8")
    if MARKER in text:
        if not all(replacement in text for _, replacement in EDITS):
            print(f"{path}: incomplete session socket patch", file=sys.stderr)
            return 1
        print(f"{path}: already patched")
        return 0
    for anchor, _ in EDITS:
        count = text.count(anchor)
        if count != 1:
            print(f"{path}: expected 1 session socket anchor, found {count}", file=sys.stderr)
            return 1
    for anchor, replacement in EDITS:
        text = text.replace(anchor, replacement, 1)
    ast.parse(text)
    path.write_text(text, encoding="utf-8")
    print(f"{path}: patched session socket group and peer UID")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
