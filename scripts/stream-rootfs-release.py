#!/usr/bin/env python3
"""Publish one RootFS artifact at a time; retain only small indexes on disk.

Selective port of parent eed4c298. Unlike the parent's language-sized batches,
this keeps at most one image (and its verified ZIP volumes) on the runner.
The local split-release-assets/generate-rootfs-manifests contracts stay intact.
No release or tag is created here. --verify-only never uploads anything.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent
INDEX_NAMES = ("rootfs.json", "rootfs_zh.json", "rootfs_en.json")
SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")


def run(*args, capture=False):
    return subprocess.run([str(a) for a in args], check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def expected_images(matrix, build_id):
    if not isinstance(matrix, dict) or not matrix:
        raise ValueError("empty or invalid build matrix")
    expected = {}
    for language, rows in matrix.items():
        if language not in ("zh", "en") or not isinstance(rows, list) or not rows:
            raise ValueError("invalid language or empty build matrix")
        for row in rows:
            if (not isinstance(row, dict) or
                    any(not isinstance(row.get(k), str) or
                        not SLUG.fullmatch(row[k]) for k in ("template", "desktop")) or
                    row.get("display_backend") != "anland-wayland"):
                raise ValueError("invalid Anland Wayland matrix row")
            artifact = f"{row['template']}-{row['desktop']}-{language}-rootfs"
            archive = (f"{row['template']}-{row['desktop']}-Wayland-Droidspaces-"
                       f"rootfs-aarch64-{build_id}-{language}.tar.xz")
            if artifact in expected:
                raise ValueError(f"duplicate matrix image: {artifact}")
            expected[artifact] = (language, row, archive)
    return expected


def select_artifacts(pages, expected):
    """Reject missing/duplicate/expired/unexpected images before any upload."""
    found, ids = {}, set()
    for page in pages:
        for artifact in page["artifacts"]:
            name = artifact["name"]
            if not name.endswith("-rootfs"):
                continue
            if name not in expected:
                raise ValueError(f"unexpected RootFS artifact: {name}")
            if name in found or artifact["id"] in ids:
                raise ValueError(f"duplicate RootFS artifact: {name}")
            if artifact.get("expired") is not False or type(artifact["id"]) is not int:
                raise ValueError(f"expired or invalid RootFS artifact: {name}")
            if artifact["id"] <= 0:
                raise ValueError(f"invalid artifact ID: {name}")
            found[name] = artifact
            ids.add(artifact["id"])
    missing = expected.keys() - found.keys()
    if missing:
        raise ValueError("missing RootFS artifacts: " + ", ".join(sorted(missing)))
    return sorted(found)


def atomic_text(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def publish(args):
    if not re.fullmatch(r"v[0-9]{8}-[0-9]{6}", args.build_id):
        raise ValueError("invalid build ID")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repo):
        raise ValueError("invalid repository")
    if not re.fullmatch(r"[1-9][0-9]*", args.run_id):
        raise ValueError("invalid workflow run ID")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.tag) or args.split_limit < 1:
        raise ValueError("invalid release tag or split limit")
    expected = expected_images(json.loads(args.matrix), args.build_id)
    if any((args.output / name).exists() for name in INDEX_NAMES) or args.expected_assets.exists():
        raise ValueError("refusing to overwrite existing release indexes or asset ledger")
    pages = json.loads(run("gh", "api", "--paginate", "--slurp",
                           f"repos/{args.repo}/actions/runs/{args.run_id}/artifacts?per_page=100",
                           capture=True))
    names = select_artifacts(pages, expected)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    entries, assets = [], set()
    base = f"https://github.com/{args.repo}/releases/download/{args.tag}"
    for number, name in enumerate(names, 1):
        language, row, archive = expected[name]
        print(f"[{number}/{len(names)}] {name}", flush=True)
        # Cleanup runs after both successful and failed uploads. A failed command
        # aborts the job before indexes/old-asset cleanup can run.
        with tempfile.TemporaryDirectory(prefix="rootfs-", dir=args.work_dir) as tmp:
            batch = Path(tmp)
            download = batch / "download"
            run("gh", "run", "download", args.run_id, "--repo", args.repo,
                "--name", name, "--dir", download)
            paths = list(download.rglob("*"))
            if (any(p.is_symlink() or not p.is_file() for p in paths) or
                    [p.name for p in paths] != [archive]):
                raise ValueError(f"unexpected archive contents: {name}")
            run("bash", SCRIPTS / "split-release-assets.sh", "--assets", download,
                "--limit", args.split_limit)
            manifest = batch / "manifest.json"
            run("bash", SCRIPTS / "generate-rootfs-manifests.sh", "--assets", download,
                "--matrix", json.dumps({language: [row]}), "--build-id", args.build_id,
                "--release-url", base, "--output", manifest)
            verified = json.loads(manifest.read_text(encoding="utf-8"))
            if (len(verified) != 1 or verified[0]["file"] != archive[:-7] or
                    verified[0]["language"] != language or
                    verified[0]["version"] != args.build_id):
                raise ValueError(f"invalid generated manifest: {name}")
            payload = sorted(download.iterdir())
            if not payload or any(not p.is_file() or p.is_symlink() for p in payload):
                raise ValueError(f"invalid release payload: {name}")
            batch_names = {p.name for p in payload}
            if assets & batch_names:
                raise ValueError(f"duplicate release assets: {name}")
            if not args.verify_only:
                run("gh", "release", "upload", args.tag, *payload,
                    "--repo", args.repo, "--clobber")
            entries.extend(verified)
            assets.update(batch_names)
        print(f"[{number}/{len(names)}] verified; local payload removed", flush=True)
    entries.sort(key=lambda e: (e["language"], e["distro"], e["name"], e["architecture"]))
    for name, language in zip(INDEX_NAMES, (None, "zh", "en")):
        selected = [e for e in entries if language is None or e["language"] == language]
        atomic_text(args.output / name, json.dumps(selected, ensure_ascii=False, indent=2) + "\n")
    atomic_text(args.expected_assets, "\n".join(sorted(assets | set(INDEX_NAMES))) + "\n")
    print(f"Verified {len(entries)} images, {len(assets)} payload assets; "
          f"verify_only={args.verify_only}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "run-id", "tag", "build-id", "matrix"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--expected-assets", type=Path, required=True)
    parser.add_argument("--split-limit", type=int, default=1900 * 1024 * 1024)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    try:
        publish(args)
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as exc:
        print(f"stream-rootfs-release: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
