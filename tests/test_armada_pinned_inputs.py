"""Regression coverage for pinned image inputs, socket peers and game defaults."""
import ast
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import struct
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = ROOT / "scripts/armada/pinned-inputs"

def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

INSTALL = load("pinned", "scripts/armada/configure/install-pinned-armada.py")
SOCKET = load("session_patch", "scripts/armada/configure/patch-armada-session-socket.py")
STABILITY = load("stability", "scripts/armada/configure/configure-sts2-stability.py")

class PinnedInputsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="armada-input-test-", dir=Path.home() / ".cache")
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.root = self.work / "root"

    def install(self, name):
        with contextlib.redirect_stdout(io.StringIO()):
            return INSTALL.install(BUNDLES / name, self.root)

    def copy_bundle(self, name="runtime"):
        target = self.work / "bundle"
        shutil.copytree(BUNDLES / name, target)
        return target

    def test_every_pinned_file_is_covered(self):
        counts = {}
        for name in ("runtime", "control", "compat"):
            manifest, files = INSTALL.read_bundle(BUNDLES / name)
            counts[name] = len(files)
            self.assertEqual(files.keys(), manifest["files"].keys())
        self.assertEqual(counts, {"runtime": 9, "control": 44, "compat": 32})

    def test_runtime_install_is_repeatable(self):
        manifest = self.install("runtime")
        before = {p: (self.root / p).read_bytes() for p in manifest["files"]}
        self.install("runtime")
        self.assertEqual(before, {p: (self.root / p).read_bytes() for p in before})
        self.assertEqual((self.root / "usr/libexec/armada/armada-control").stat().st_mode & 0o777, 0o755)

    def test_plugin_install_removes_stale_files(self):
        target = self.root / "usr/share/decky-plugins/armada-control"
        target.mkdir(parents=True)
        (target / "obsolete.py").write_text("stale")
        manifest = self.install("control")
        self.assertFalse((target / "obsolete.py").exists())
        self.install("control")
        actual = {p.relative_to(self.root).as_posix() for p in target.rglob("*") if p.is_file()}
        self.assertEqual(actual, set(manifest["files"]))

    def test_corrupt_archive_is_rejected_before_writes(self):
        bundle = self.copy_bundle()
        archive = bundle / "payload.zip"
        archive.write_bytes(archive.read_bytes() + b"corrupt")
        with self.assertRaisesRegex(ValueError, "archive SHA256 mismatch"):
            INSTALL.install(bundle, self.root)
        self.assertFalse(self.root.exists())

    def test_incorrect_file_digest_is_rejected_before_writes(self):
        bundle = self.copy_bundle()
        lock = bundle / "lock.json"
        manifest = json.loads(lock.read_text())
        next(iter(manifest["files"].values()))["sha256"] = "0" * 64
        lock.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            INSTALL.install(bundle, self.root)
        self.assertFalse(self.root.exists())

    def test_traversal_and_unexpected_destinations_are_rejected(self):
        for name in ("../escape", "/usr/lib/armada/escape", "etc/shadow", "usr/lib/armada/../escape"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                INSTALL.safe_path(name)

    def test_symlink_destination_is_rejected(self):
        outside = self.work / "outside"
        outside.mkdir()
        self.root.mkdir()
        (self.root / "usr").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic link destination"):
            self.install("runtime")
        self.assertEqual(list(outside.iterdir()), [])

    def raw_control(self):
        _, files = INSTALL.read_bundle(BUNDLES / "runtime")
        return files["usr/libexec/armada/armada-control"]

    def patched_control(self):
        target = self.work / "armada-control"
        target.write_bytes(self.raw_control())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(SOCKET.main(["patch", str(target)]), 0)
        return target

    def test_socket_patch_repeated_and_partial_patch_rejected(self):
        target = self.patched_control()
        before = target.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(SOCKET.main(["patch", str(target)]), 0)
        self.assertEqual(target.read_bytes(), before)
        target.write_text(target.read_text().replace("uid != session_uid", "uid != -1"))
        bad = target.read_bytes()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(SOCKET.main(["patch", str(target)]), 0)
        self.assertEqual(target.read_bytes(), bad)

    def test_socket_anchor_failure_does_not_partially_patch(self):
        target = self.work / "armada-control"
        bad = self.raw_control().replace(b"    if uid == 0:", b"    if uid < 1:")
        target.write_bytes(bad)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(SOCKET.main(["patch", str(target)]), 0)
        self.assertEqual(target.read_bytes(), bad)

    def session_handler(self):
        tree = ast.parse(self.patched_control().read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "handle_session")
        namespace = dict(os=os, pwd=pwd, socket=socket, struct=struct, PERF=types.SimpleNamespace(reapply=lambda: {"applied": True}))
        exec(compile(ast.Module(body=[node], type_ignores=[]), "handle_session", "exec"), namespace)
        return namespace["handle_session"]

    def test_real_peer_can_use_session_handler(self):
        handler = self.session_handler()
        user = pwd.getpwuid(os.getuid()).pw_name
        conn, peer = socket.socketpair()
        self.addCleanup(peer.close)
        with patch.dict(os.environ, {"ARMADA_SESSION_USER": user}), conn:
            if os.getuid() == 0:
                with self.assertRaises(ValueError):
                    handler({"action": "reapply_perf"}, conn)
            else:
                self.assertEqual(handler({"action": "reapply_perf"}, conn), {"applied": True})

    def test_root_and_other_uid_are_rejected(self):
        handler = self.session_handler()
        account = pwd.getpwuid(os.getuid())
        for uid in (0, account.pw_uid + 10000):
            conn = types.SimpleNamespace(getsockopt=lambda *_, uid=uid: struct.pack("3i", 123, uid, 123))
            with patch.dict(os.environ, {"ARMADA_SESSION_USER": account.pw_name}), self.assertRaisesRegex(ValueError, "session user"):
                handler({"action": "reapply_perf"}, conn)

    def game_config(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return path

    def test_stability_initialization_preserves_global_and_other_games(self):
        defaults = self.game_config("usr/share/armada/game-tweaks.json", {"global": {"box64Profile": "default"}})
        local = self.game_config("etc/armada/game-tweaks.json", {"global": {"box64Profile": "fast"}, "games": {"123": {"nice": 3}}})
        with contextlib.redirect_stdout(io.StringIO()):
            STABILITY.configure(self.root)
        data = json.loads(local.read_text())
        self.assertEqual(data["global"], {"box64Profile": "fast"})
        self.assertEqual(data["games"], {"123": {"nice": 3}, "2868840": {"box64Profile": "default"}})
        before = (defaults.read_bytes(), local.read_bytes())
        with contextlib.redirect_stdout(io.StringIO()):
            STABILITY.configure(self.root)
        self.assertEqual(before, (defaults.read_bytes(), local.read_bytes()))

    def test_stability_preserves_explicit_game_choice(self):
        self.game_config("usr/share/armada/game-tweaks.json", {"global": {}})
        local = self.game_config("etc/armada/game-tweaks.json", {"games": {"2868840": {"box64Profile": "compatible"}}})
        before = local.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            STABILITY.configure(self.root)
        self.assertEqual(before, local.read_bytes())

    def test_stability_invalid_local_does_not_modify_defaults(self):
        defaults = self.game_config("usr/share/armada/game-tweaks.json", {"global": {}})
        local = self.game_config("etc/armada/game-tweaks.json", {})
        local.write_text("broken json")
        before = defaults.read_bytes()
        with self.assertRaises(ValueError):
            STABILITY.configure(self.root)
        self.assertEqual(defaults.read_bytes(), before)

if __name__ == "__main__":
    unittest.main()
