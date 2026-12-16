#!/usr/bin/env python3
"""Fetch the nvidia patches CachyOS applied to a given linux-cachyos build.

Finds the newest CachyOS/linux-cachyos commit whose linux-cachyos/PKGBUILD has
the requested _major/_minor/pkgrel/_nv_ver, reads the misc/nvidia/*.patch
entries it lists, and fetches them from cachyos/kernel-patches at the newest
master commit not after that linux-cachyos commit. Writes the patches to
--out-dir (replacing any *.patch there) and prints a JSON summary.

CachyOS sometimes rebuilds with a higher pkgrel in the repo before (or
without) a PKGBUILD commit. Then the newest commit with a lower pkgrel is
used, but only once the repo build is FALLBACK_AFTER old; before that,
--resolve-only reports ready=false so CI waits for the bump.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LINUX_CACHYOS = "https://github.com/CachyOS/linux-cachyos"
KERNEL_PATCHES = "https://github.com/cachyos/kernel-patches"
PKGBUILD_PATH = "linux-cachyos/PKGBUILD"
MAX_COMMITS = 400
FALLBACK_AFTER = 48 * 3600

NV_PATCH_RE = re.compile(r"\$\{?_patchsource\}?/misc/nvidia/([A-Za-z0-9._+-]+\.patch)")
VAR_RE = re.compile(r"^(_major|_minor|pkgrel|_nv_ver|_tagrel)=['\"]?([^'\"\s#]*)")


def git(*args, cwd=None, text=True):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True, text=text).stdout


def clone(url, dest):
    dest = Path(dest)
    if (dest / ".git").exists() or (dest / "HEAD").exists():
        git("fetch", "-q", "--filter=blob:none", "origin", cwd=dest)
    else:
        git("clone", "-q", "--filter=blob:none", "--no-checkout", url, str(dest))
    return dest


def pkgbuild_vars(text):
    found = {}
    for line in text.splitlines():
        m = VAR_RE.match(line)
        if m and m.group(1) not in found:
            found[m.group(1)] = m.group(2)
    return found


def nvidia_patches(text):
    names = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for name in NV_PATCH_RE.findall(line):
            if name not in names:
                names.append(name)
    return names


def find_commit(repo, pkgver, pkgrel, nv_ver, allow_fallback):
    fallback = None
    log = git("log", f"-{MAX_COMMITS}", "--format=%H %cI", "origin/HEAD", "--", PKGBUILD_PATH, cwd=repo)
    for line in log.splitlines():
        sha, date = line.split()
        text = git("show", f"{sha}:{PKGBUILD_PATH}", cwd=repo)
        v = pkgbuild_vars(text)
        if f"{v.get('_major')}.{v.get('_minor')}" != pkgver or v.get("_nv_ver") != nv_ver:
            continue
        if v.get("pkgrel") == pkgrel:
            return sha, date, v, text
        if fallback is None and v.get("pkgrel", "").isdigit() and pkgrel.isdigit() and int(v["pkgrel"]) < int(pkgrel):
            fallback = sha, date, v, text
    if fallback and allow_fallback:
        print(f"warning=pkgrel_fallback wanted={pkgrel} using={fallback[2]['pkgrel']} commit={fallback[0]}", file=sys.stderr)
        return fallback
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel-ver", required=True, help="linux-cachyos pkgver-pkgrel, e.g. 7.3.8-1")
    ap.add_argument("--nv-ver", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--work-dir", required=True, help="where the git clones are kept")
    ap.add_argument("--kernel-builddate", type=int, default=0, help="repo BUILDDATE of linux-cachyos (epoch)")
    ap.add_argument("--resolve-only", action="store_true", help="only report whether a PKGBUILD commit is usable yet")
    args = ap.parse_args()

    pkgver, pkgrel = args.kernel_ver.rsplit("-", 1)
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)

    lc = clone(LINUX_CACHYOS, work / "linux-cachyos")
    age = time.time() - args.kernel_builddate if args.kernel_builddate else 0
    hit = find_commit(lc, pkgver, pkgrel, args.nv_ver, age >= FALLBACK_AFTER)
    if args.resolve_only:
        ready = "true" if hit else "false"
        print(f"ready={ready} commit={hit[0] if hit else ''} kernel_build_age_h={age / 3600:.1f}")
        if gh_out := os.environ.get("GITHUB_OUTPUT"):
            with open(gh_out, "a") as fh:
                fh.write(f"ready={ready}\n")
        return
    if not hit:
        raise SystemExit(
            f"error=no_matching_pkgbuild_commit repo={LINUX_CACHYOS} path={PKGBUILD_PATH} "
            f"pkgver={pkgver} pkgrel={pkgrel} _nv_ver={args.nv_ver} searched={MAX_COMMITS}"
        )
    lc_sha, lc_date, lc_vars, text = hit

    names = nvidia_patches(text)
    if not names:
        raise SystemExit(f"error=no_nvidia_patches_listed commit={lc_sha}")

    kp = clone(KERNEL_PATCHES, work / "kernel-patches")
    kp_sha = git("rev-list", "-1", "--first-parent", f"--before={lc_date}", "origin/HEAD", cwd=kp).strip()
    if not kp_sha:
        raise SystemExit(f"error=no_kernel_patches_commit before={lc_date}")
    kp_date = git("show", "-s", "--format=%cI", kp_sha, cwd=kp).strip()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.patch"):
        old.unlink()

    major = lc_vars["_major"]
    patches = []
    for name in sorted(names):
        path = f"{major}/misc/nvidia/{name}"
        try:
            data = git("show", f"{kp_sha}:{path}", cwd=kp, text=False)
        except subprocess.CalledProcessError:
            raise SystemExit(f"error=patch_missing commit={kp_sha} path={path}")
        (out / name).write_bytes(data)
        patches.append({"name": name, "sha256": hashlib.sha256(data).hexdigest()})

    set_hash = hashlib.sha256("".join(p["name"] + p["sha256"] for p in patches).encode()).hexdigest()
    tagrel = lc_vars.get("_tagrel") or "1"
    srcname = f"cachyos-{pkgver}-{tagrel}"
    result = {
        "linux_cachyos_commit": lc_sha,
        "linux_cachyos_commit_date": lc_date,
        "tagrel": tagrel,
        "kernel_source_url": f"https://github.com/CachyOS/linux/releases/download/{srcname}/{srcname}.tar.gz",
        "kernel_patches_commit": kp_sha,
        "kernel_patches_commit_date": kp_date,
        "patches": patches,
        "patch_set_sha256": set_hash,
    }
    print(json.dumps(result, indent=2))

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as fh:
            fh.write(f"kernel_source_url={result['kernel_source_url']}\n")
            fh.write(f"result={json.dumps(result, separators=(',', ':'))}\n")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(exc.stderr if isinstance(exc.stderr, str) else exc.stderr.decode(errors="replace"))
        raise
