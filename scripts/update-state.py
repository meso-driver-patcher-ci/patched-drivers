#!/usr/bin/env python3
"""Merge a detect plan (and the cachyos patch lookup) into state/built.json."""

import argparse
import json
from pathlib import Path

UPSTREAM_KEYS = ("kernel", "headers", "nvidia_open", "nv_ver", "nvidia_utils", "nvidia_utils_repo")
NVIDIA_PKG = "linux-cachyos-nvidia-open-frl"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--patches", help="find-cachyos-patches.py output")
    ap.add_argument("--state", default="state/built.json")
    args = ap.parse_args()

    plan = json.loads(Path(args.plan).read_text())
    patches = json.loads(Path(args.patches).read_text()) if args.patches else None
    path = Path(args.state)
    state = json.loads(path.read_text()) if path.exists() else {}

    state["upstream"] = {k: plan["upstream"][k] for k in UPSTREAM_KEYS}
    pkgs = state.setdefault("packages", {})
    for name, info in plan["packages"].items():
        if not info["build"]:
            continue
        entry = dict(info["state"])
        if name == NVIDIA_PKG and patches:
            entry["linux_cachyos_commit"] = patches["linux_cachyos_commit"]
            entry["kernel_patches_commit"] = patches["kernel_patches_commit"]
            entry["patch_set_sha256"] = patches["patch_set_sha256"]
        pkgs[name] = entry

    state["packages"] = dict(sorted(pkgs.items()))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n")


if __name__ == "__main__":
    main()
