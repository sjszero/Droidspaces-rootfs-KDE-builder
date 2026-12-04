#!/usr/bin/env python3
"""Choose a conservative box64 preset for Slay the Spire 2's Godot/.NET runtime.

Fast can abort during asset preloading with Disposable not registered from
Godot.Variant.Disposer.Finalize. Keep global preferences and explicit per-game
choices; initialize this game's preset to the tested default profile.
"""
import argparse
import json
import os
from pathlib import Path
import tempfile

APPID = "2868840"

def configure(root):
    defaults = root / "usr/share/armada/game-tweaks.json"
    overrides = root / "etc/armada/game-tweaks.json"
    pending = []
    # Parse and validate all files before changing either of them.
    for path in (defaults, overrides):
        if not path.exists() and path == overrides:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("games", {}), dict):
            raise ValueError(f"{path}: expected an object with a games object")
        games = data.setdefault("games", {})
        game = games.setdefault(APPID, {})
        if not isinstance(game, dict):
            raise ValueError(f"{path}: invalid game settings")
        if game.get("enabled") is False:
            continue
        if "box64Profile" in game or isinstance(game.get("box64Config"), dict):
            continue
        game["box64Profile"] = "default"
        pending.append((path, json.dumps(data, indent=2) + chr(10)))
    for path, text in pending:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".sts2-stability-", delete=False) as output:
            temporary = Path(output.name)
            try:
                output.write(text)
                output.flush()
                temporary.chmod(path.stat().st_mode & 0o777)
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        print(f"{path}: initialized Slay the Spire 2 box64 profile to default")
    if not pending:
        print("Slay the Spire 2 profile already configured")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/"))
    args = parser.parse_args()
    try:
        configure(args.root)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Slay the Spire 2 stability: {error}\n")

if __name__ == "__main__":
    main()
