#!/usr/bin/env bash
# Build every package the plan marks for building, as the current (non-root) user.
#
# usage: build-packages.sh <plan.json> <repo-root> <out-dir> <work-dir>
# env:   GPGKEY (signing key fingerprint; packages are signed when set)
set -euo pipefail

plan=$(readlink -f "$1")
root=$(readlink -f "$2")
out=$3
work=$4
mkdir -p "$out" "$work"
out=$(readlink -f "$out")

jq_py() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); $1" "$plan" "${@:2}"; }

kernel_ver=$(jq_py 'print(d["upstream"]["kernel"])')
nv_ver=$(jq_py 'print(d["upstream"]["nv_ver"])')
mapfile -t pkgs < <(jq_py '[print(k) for k, v in d["packages"].items() if v["build"]]')

sign=()
[[ -n ${GPGKEY:-} ]] && sign=(--sign --key "$GPGKEY")

for pkg in "${pkgs[@]}"; do
  pkg_rel=$(jq_py 'print(d["packages"][sys.argv[2]]["state"]["pkg_rel"])' "$pkg")
  echo "::group::makepkg $pkg KERNEL_VER=$kernel_ver NV_VER=$nv_ver PKG_REL=$pkg_rel"
  rm -rf "${work:?}/$pkg"
  cp -R "$root/pkgs/$pkg" "$work/$pkg"
  (
    cd "$work/$pkg"
    KERNEL_VER=$kernel_ver NV_VER=$nv_ver PKG_REL=$pkg_rel PKGDEST=$out \
      makepkg -d --noconfirm --cleanbuild "${sign[@]}"
  )
  echo "::endgroup::"
done

ls -l "$out"
