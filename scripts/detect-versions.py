#!/usr/bin/env python3
"""Read upstream CachyOS/Arch versions and decide what to build.

Prints a JSON plan to stdout. With GITHUB_OUTPUT set, also writes
build/kernel_ver/nv_ver/plan outputs for later jobs.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib_pacman_db import first, load_db  # noqa: E402

CACHY_MIRROR = os.environ.get("CACHY_MIRROR", "https://mirror.cachyos.org/repo")
ARCH_MIRROR = os.environ.get("ARCH_MIRROR", "https://geo.mirror.pkgbuild.com")

KERNEL_REPO = "cachyos-znver4"
# Target pacman.conf order, used to resolve nvidia-utils the way the target would.
REPOS = [
    ("cachyos-znver4", f"{CACHY_MIRROR}/x86_64_v4/cachyos-znver4/cachyos-znver4.db"),
    ("cachyos-core-znver4", f"{CACHY_MIRROR}/x86_64_v4/cachyos-core-znver4/cachyos-core-znver4.db"),
    ("cachyos-extra-znver4", f"{CACHY_MIRROR}/x86_64_v4/cachyos-extra-znver4/cachyos-extra-znver4.db"),
    ("cachyos", f"{CACHY_MIRROR}/x86_64/cachyos/cachyos.db"),
    ("core", f"{ARCH_MIRROR}/core/os/x86_64/core.db"),
    ("extra", f"{ARCH_MIRROR}/extra/os/x86_64/extra.db"),
]

# Upstream fields each package's build depends on.
PACKAGES = {
    "linux-cachyos-nvidia-open-frl": ("kernel", "nv_ver", "nvidia_utils"),
    "linux-cachyos-rtw89-frame": ("kernel",),
}

# Replaced from upstream at build time, so not part of the source identity.
HASH_EXCLUDE_DIRS = {"cachyos-patches"}


def source_hash(repo_root, pkg):
    rel = f"pkgs/{pkg}"
    out = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", rel],
        capture_output=True, check=True,
    ).stdout
    files = sorted({f for f in out.decode().split("\0") if f})
    if not files:
        raise SystemExit(f"error=no_files path={rel}")
    h = hashlib.sha256()
    for f in files:
        parts = Path(f).relative_to(rel).parts
        if parts[0] in HASH_EXCLUDE_DIRS:
            continue
        path = repo_root / f
        if not path.is_file():
            continue  # deleted in worktree
        h.update(f.encode() + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()


def split_dep(dep):
    for op in (">=", "<=", "=", ">", "<"):
        if op in dep:
            name, ver = dep.split(op, 1)
            return name, op, ver
    return dep, None, None


def read_upstream():
    dbs = {}

    def db(repo):
        if repo not in dbs:
            url = dict(REPOS)[repo]
            print(f"fetch {url}", file=sys.stderr)
            dbs[repo] = load_db(url)
        return dbs[repo]

    kdb = db(KERNEL_REPO)
    missing = [p for p in ("linux-cachyos", "linux-cachyos-headers", "linux-cachyos-nvidia-open") if p not in kdb]
    if missing:
        raise SystemExit(f"error=missing_packages repo={KERNEL_REPO} packages={','.join(missing)}")

    kernel = first(kdb["linux-cachyos"], "VERSION")
    headers = kdb["linux-cachyos-headers"]
    nvopen = kdb["linux-cachyos-nvidia-open"]

    nv_ver = None
    nv_pin_kernel = None
    for dep in nvopen.get("DEPENDS", []):
        name, op, ver = split_dep(dep)
        if name == "nvidia-utils" and op == "=":
            nv_ver = ver
        elif name == "linux-cachyos" and op == "=":
            nv_pin_kernel = ver
    if not nv_ver:
        raise SystemExit("error=no_nvidia_utils_pin package=linux-cachyos-nvidia-open")

    nvu_repo = nvu_ver = None
    for repo, _ in REPOS:
        pkg = db(repo).get("nvidia-utils")
        if pkg:
            nvu_repo, nvu_ver = repo, first(pkg, "VERSION")
            break
    if not nvu_ver:
        raise SystemExit("error=not_found package=nvidia-utils")

    return {
        "kernel": kernel,
        "kernel_builddate": int(first(kdb["linux-cachyos"], "BUILDDATE") or 0),
        "headers": first(headers, "VERSION"),
        "headers_filename": first(headers, "FILENAME"),
        "headers_sha256": first(headers, "SHA256SUM"),
        "headers_url": f"{CACHY_MIRROR}/x86_64_v4/{KERNEL_REPO}/{first(headers, 'FILENAME')}",
        "nvidia_open": first(nvopen, "VERSION"),
        "nvidia_open_builddate": int(first(nvopen, "BUILDDATE") or 0),
        "nvidia_open_kernel_pin": nv_pin_kernel,
        "nv_ver": nv_ver,
        "nvidia_utils": nvu_ver,
        "nvidia_utils_repo": nvu_repo,
    }


def plan(upstream, state, repo_root, force):
    problems = []
    if upstream["headers"] != upstream["kernel"]:
        problems.append(f"headers_mismatch linux-cachyos={upstream['kernel']} linux-cachyos-headers={upstream['headers']}")
    if upstream["nvidia_open"] != upstream["kernel"]:
        problems.append(f"nvidia_open_mismatch linux-cachyos={upstream['kernel']} linux-cachyos-nvidia-open={upstream['nvidia_open']}")
    if upstream["nvidia_open_kernel_pin"] not in (None, upstream["kernel"]):
        problems.append(f"nvidia_open_pin_mismatch linux-cachyos={upstream['kernel']} pin={upstream['nvidia_open_kernel_pin']}")

    warnings = []
    nvu_pkgver = upstream["nvidia_utils"].split(":")[-1].rsplit("-", 1)[0]
    if nvu_pkgver != upstream["nv_ver"]:
        warnings.append(
            f"nvidia_utils_mismatch nvidia-utils={upstream['nvidia_utils']} repo={upstream['nvidia_utils_repo']} "
            f"pin={upstream['nv_ver']}"
        )

    old_pkgs = (state or {}).get("packages", {})
    pkgs = {}
    for name, keys in PACKAGES.items():
        old = old_pkgs.get(name, {})
        entry = {k: upstream[k] for k in keys}
        entry["source_hash"] = source_hash(repo_root, name)
        reasons = []
        changed = [k for k in keys if old.get(k) != entry[k]]
        if changed:
            reasons.append("upstream:" + ",".join(changed))
            pkg_rel = 1
        else:
            pkg_rel = int(old.get("pkg_rel", 0)) + 1
            if old.get("source_hash") != entry["source_hash"]:
                reasons.append("source")
            if force:
                reasons.append("force")
        entry["pkg_rel"] = pkg_rel if reasons else int(old.get("pkg_rel", 1))
        pkgs[name] = {"build": bool(reasons) and not problems, "reasons": reasons, "state": entry}

    return {
        "ready": not problems,
        "problems": problems,
        "warnings": warnings,
        "build": any(p["build"] for p in pkgs.values()),
        "upstream": upstream,
        "packages": pkgs,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="state/built.json")
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    repo_root = Path(args.repo_root).resolve()
    state_path = repo_root / args.state
    state = json.loads(state_path.read_text()) if state_path.exists() else {}

    result = plan(read_upstream(), state, repo_root, args.force)
    print(json.dumps(result, indent=2))

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        up = result["upstream"]
        with open(gh_out, "a") as fh:
            fh.write(f"build={'true' if result['build'] else 'false'}\n")
            fh.write(f"kernel_ver={up['kernel']}\n")
            fh.write(f"nv_ver={up['nv_ver']}\n")
            fh.write(f"kernel_builddate={up['kernel_builddate']}\n")
            drivers = ", ".join(n for n, pk in result["packages"].items() if pk["build"])
            fh.write(f"drivers={drivers}\n")
            fh.write(f"plan={json.dumps(result, separators=(',', ':'))}\n")
    if os.environ.get("GITHUB_ACTIONS"):
        for p in result["problems"]:
            print(f"::warning::{p}")
        for w in result["warnings"]:
            print(f"::warning::{w}")


if __name__ == "__main__":
    main()
