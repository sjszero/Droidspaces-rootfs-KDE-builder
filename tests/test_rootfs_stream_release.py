"""Replay streaming with fake GitHub transport and real ZIP/index tools."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/stream-rootfs-release.py"
BUILD = "v20270101-100000"
ROW = {"template": "Debian-13", "desktop": "kde", "display_backend": "anland-wayland"}
MATRIX = {"zh": [ROW], "en": [{**ROW, "template": "Fedora-44", "desktop": "niri"}]}
SPEC = importlib.util.spec_from_file_location("stream_rootfs", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
FAKE_GH = r'''
import json, os
from pathlib import Path
import shutil, sys
cfg = json.loads(Path(os.environ["FAKE_GH_CONFIG"]).read_text())
a = sys.argv[1:]
with open(cfg["log"], "a") as log:
    log.write(json.dumps(a) + "\n")
if a[0] == "api":
    assert "--paginate" in a and "--slurp" in a
    print(json.dumps(cfg["pages"]))
elif a[:2] == ["run", "download"]:
    # The previous image and all its volumes must be gone before the next fetch.
    assert not list(Path(cfg["work"]).rglob("*.tar.xz*")), "previous payload retained"
    name = a[a.index("--name") + 1]
    dest = Path(a[a.index("--dir") + 1])
    shutil.copytree(Path(cfg["fixtures"]) / name, dest, symlinks=True)
elif a[:2] == ["release", "upload"]:
    if cfg.get("fail_upload"):
        sys.exit(13)
    for value in a[3:a.index("--repo")]:
        path = Path(value)
        assert path.is_file()
        shutil.copy2(path, Path(cfg["remote"]) / path.name)
else:
    sys.exit("unexpected gh command: " + str(a))
'''


class ArtifactPreflightTests(unittest.TestCase):
    def test_duplicate_matrix_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate matrix"):
            MODULE.expected_images({"zh": [ROW, ROW]}, BUILD)

    def test_invalid_matrix_is_rejected(self):
        for matrix in ({}, {"zh": []}, {"fr": [ROW]}, {"zh": [{**ROW, "template": "../x"}]},
                       {"zh": [{**ROW, "display_backend": "x11"}]}):
            with self.subTest(matrix=matrix), self.assertRaises(ValueError):
                MODULE.expected_images(matrix, BUILD)

    def test_pagination_keeps_all_expected_images(self):
        expected = MODULE.expected_images(MATRIX, BUILD)
        artifacts = [{"id": i, "name": name, "expired": False}
                     for i, name in enumerate(expected, 1)]
        pages = [{"artifacts": artifacts[:1]}, {"artifacts": artifacts[1:]}]
        self.assertEqual(MODULE.select_artifacts(pages, expected), sorted(expected))


@unittest.skipUnless(shutil.which("jq") and shutil.which("zip") and
                     (shutil.which("7z") or shutil.which("7zz")), "requires jq, zip, 7-Zip")
class StreamReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="rootfs-stream-test-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(f"#!{sys.executable}\n" + FAKE_GH)
        gh.chmod(0o755)
        self.fixtures = self.base / "fixtures"
        self.fixtures.mkdir()
        self.remote = self.base / "remote"
        self.remote.mkdir()
        self.work = self.base / "work"
        self.output = self.base / "indexes"
        self.ledger = self.base / "expected.txt"
        self.log = self.base / "calls.jsonl"
        self.config_file = self.base / "config.json"
        self.images = MODULE.expected_images(MATRIX, BUILD)
        self.original = {}
        artifacts = []
        for i, (name, (_, _, archive)) in enumerate(self.images.items(), 1):
            directory = self.fixtures / name
            directory.mkdir()
            self.original[archive] = bytes([i]) * 8192
            (directory / archive).write_bytes(self.original[archive])
            artifacts.append({"id": i, "name": name, "expired": False})
        self.cfg = {"pages": [{"artifacts": artifacts[:1]}, {"artifacts": artifacts[1:]}],
                    "fixtures": str(self.fixtures), "remote": str(self.remote),
                    "work": str(self.work), "log": str(self.log)}

    def invoke(self, *extra):
        self.config_file.write_text(json.dumps(self.cfg))
        env = {**os.environ, "PATH": f"{self.bin}:/usr/bin:/bin",
               "FAKE_GH_CONFIG": str(self.config_file)}
        return subprocess.run([sys.executable, str(SCRIPT), "--repo", "test/rootfs",
                               "--run-id", "123", "--tag", "rolling", "--build-id", BUILD,
                               "--matrix", json.dumps(MATRIX), "--work-dir", str(self.work),
                               "--output", str(self.output), "--expected-assets", str(self.ledger),
                               *extra], env=env, capture_output=True, text=True, timeout=20)

    def calls(self):
        return list(map(json.loads, self.log.read_text().splitlines())) if self.log.exists() else []

    def assert_no_publication(self):
        self.assertFalse((self.output / "rootfs.json").exists())
        self.assertFalse(self.ledger.exists())
        self.assertEqual(list(self.work.rglob("*.tar.xz*")), [])

    def test_single_image_lifetime_and_final_bilingual_indexes(self):
        p = self.invoke()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual([c[:2] for c in self.calls()],
                         [["api", "--paginate"], ["run", "download"], ["release", "upload"],
                          ["run", "download"], ["release", "upload"]])
        entries = json.loads((self.output / "rootfs.json").read_text())
        self.assertEqual([e["language"] for e in entries], ["en", "zh"])
        for entry in entries:
            content = self.original[entry["file"] + ".tar.xz"]
            self.assertEqual(entry["sha256"], hashlib.sha256(content).hexdigest())
            self.assertEqual(entry["size_bytes"], len(content))
        self.assertEqual(len(json.loads((self.output / "rootfs_zh.json").read_text())), 1)
        self.assertEqual(len(json.loads((self.output / "rootfs_en.json").read_text())), 1)
        self.assertEqual(set(self.ledger.read_text().splitlines()),
                         set(self.original) | set(MODULE.INDEX_NAMES))
        self.assertEqual(list(self.work.iterdir()), [])

    def test_verify_only_runs_validation_but_never_uploads(self):
        p = self.invoke("--verify-only")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse(any(c[:2] == ["release", "upload"] for c in self.calls()))
        self.assertTrue(self.ledger.exists())
        self.assertEqual(list(self.remote.iterdir()), [])
        self.assertEqual(list(self.work.iterdir()), [])

    def test_zip_volumes_and_sidecars_survive_streaming(self):
        p = self.invoke("--split-limit", "4096")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        entries = json.loads((self.output / "rootfs.json").read_text())
        seven = shutil.which("7zz") or shutil.which("7z")
        for e in entries:
            self.assertTrue(e["split"])
            self.assertEqual(e["split_format"], "zip")
            archive = e["file"] + ".tar.xz"
            parts = (self.remote / (archive + ".parts")).read_text().splitlines()
            self.assertGreater(len(parts), 1)
            self.assertTrue(all((self.remote / part).stat().st_size <= 4096 for part in parts))
            extracted = self.base / e["language"]
            check = subprocess.run([seven, "x", "-bd", "-bso0", f"-o{extracted}",
                                    str(self.remote / parts[0])], capture_output=True, timeout=5)
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertEqual((extracted / archive).read_bytes(), self.original[archive])
            self.assertIn(archive + ".size", self.ledger.read_text().splitlines())
        self.assertEqual(list(self.work.iterdir()), [])

    def test_failed_upload_stops_next_download_and_withholds_indexes(self):
        self.cfg["fail_upload"] = True
        p = self.invoke()
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(sum(c[:2] == ["run", "download"] for c in self.calls()), 1)
        self.assert_no_publication()

    def test_missing_expired_duplicate_and_unexpected_artifacts_fail_preflight(self):
        original = json.loads(json.dumps(self.cfg["pages"]))
        for mode in ("missing", "expired", "duplicate", "unexpected"):
            with self.subTest(mode=mode):
                pages = json.loads(json.dumps(original))
                first = pages[0]["artifacts"][0]
                if mode == "missing":
                    pages[0]["artifacts"] = []
                elif mode == "expired":
                    first["expired"] = True
                elif mode == "duplicate":
                    pages[0]["artifacts"].append(first.copy())
                else:
                    pages[0]["artifacts"].append({"id": 99, "name": "wrong-rootfs", "expired": False})
                self.cfg["pages"] = pages
                if self.log.exists():
                    self.log.unlink()
                p = self.invoke()
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertEqual(len(self.calls()), 1)
                self.assert_no_publication()

    def test_extra_archive_in_artifact_is_rejected(self):
        first = next(iter(self.images))
        (self.fixtures / first / "unexpected.tar.xz").write_bytes(b"wrong")
        p = self.invoke()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unexpected archive contents", p.stderr)
        self.assert_no_publication()

    def test_symlink_in_artifact_is_rejected(self):
        first = next(iter(self.images))
        archive = self.images[first][2]
        source = self.fixtures / first / archive
        source.unlink()
        source.symlink_to(self.config_file)
        p = self.invoke()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unexpected archive contents", p.stderr)
        self.assert_no_publication()

    def test_splitter_failure_never_uploads_or_creates_indexes(self):
        fake_zip = self.bin / "zip"
        fake_zip.write_text("#!/bin/sh\nexit 7\n")
        fake_zip.chmod(0o755)
        p = self.invoke("--split-limit", "4096")
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(any(c[:2] == ["release", "upload"] for c in self.calls()))
        self.assert_no_publication()

    def test_existing_indexes_are_not_overwritten(self):
        self.output.mkdir()
        index = self.output / "rootfs.json"
        index.write_text("preserve me\n")
        p = self.invoke()
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(index.read_text(), "preserve me\n")
        self.assertEqual(self.calls(), [])


class StreamWorkflowTests(unittest.TestCase):
    def test_release_job_uses_streaming_and_publishes_indexes_last(self):
        workflow = (ROOT / ".github/workflows/build-rootfs-all-wayland.yml").read_text()
        job = workflow.split("  release:\n", 1)[1].split("  sync-cnb:\n", 1)[0]
        self.assertIn("actions: read", job)
        self.assertIn("contents: write", job)
        self.assertIn("scripts/stream-rootfs-release.py", job)
        self.assertNotIn("actions/download-artifact", job)
        self.assertIn('flags+=(--verify-only)', job)
        self.assertIn('test -s "$expected"', job)
        self.assertNotIn('find release-assets -maxdepth', job)
        self.assertLess(job.index("scripts/stream-rootfs-release.py"),
                        job.index("最后上传 RootFS 索引"))
        self.assertLess(job.index("最后上传 RootFS 索引"), job.index("删除旧资产并发布 Release"))
        self.assertNotIn("--method PATCH", job[:job.index("scripts/stream-rootfs-release.py")])
        self.assertGreater(job.index("--method PATCH"), job.index("最后上传 RootFS 索引"))


if __name__ == "__main__":
    unittest.main()