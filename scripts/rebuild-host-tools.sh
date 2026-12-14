#!/usr/bin/env bash
# Rebuild the host tools shipped in the linux-cachyos headers that use AVX-512
# (objtool always) from the matching kernel source, with generic flags and the
# installed clang, and install them over the shipped binaries.
#
# usage: rebuild-host-tools.sh <kuname> <cachyos-source-tarball-url>
# env:   BUILD_DIR (default /usr/lib/modules/<kuname>/build), WORK_DIR
set -euo pipefail

kuname=$1
src_url=$2
build=${BUILD_DIR:-/usr/lib/modules/$kuname/build}
work=${WORK_DIR:-$(mktemp -d)}
here=$(dirname "$(readlink -f "$0")")

pkgver=${kuname%%-*}
kver=${pkgver%.0}
korg_url="https://cdn.kernel.org/pub/linux/kernel/v${kver%%.*}.x/linux-${kver}.tar.xz"

targets=(tools/objtool/objtool)
while IFS= read -r f; do
  [[ " ${targets[*]} " == *" $f "* ]] || targets+=("$f")
done < <(python3 "$here/scan-avx512.py" "$build")
echo "targets=${targets[*]}"

mkdir -p "$work"
src=$work/src
if [[ ! -f $src/Makefile ]]; then
  if curl -fsSL --retry 3 -o "$work/src.tar" "$src_url"; then
    echo "source=$src_url"
  else
    echo "::warning::source_fallback url=$korg_url"
    curl -fsSL --retry 3 -o "$work/src.tar" "$korg_url"
    echo "source=$korg_url"
  fi
  rm -rf "$src" && mkdir -p "$src"
  tar -xf "$work/src.tar" -C "$src" --strip-components=1
  rm -f "$work/src.tar"
fi

unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS RUSTFLAGS KCFLAGS
tc=(LLVM=1 CC=clang LD=ld.lld AR=llvm-ar HOSTCC=clang HOSTCXX=clang++ HOSTLD=ld.lld HOSTAR=llvm-ar)
clang --version | head -1

prepared=
for t in "${targets[@]}"; do
  case $t in
    tools/objtool/objtool)
      make -s -C "$src/tools/objtool" "${tc[@]}" -j"$(nproc)" ;;
    tools/bpf/resolve_btfids/resolve_btfids)
      make -s -C "$src/tools/bpf/resolve_btfids" "${tc[@]}" -j"$(nproc)" ;;
    scripts/*)
      if [[ -z $prepared ]]; then
        cp "$build/.config" "$src/.config"
        make -s -C "$src" "${tc[@]}" olddefconfig
        make -s -C "$src" "${tc[@]}" -j"$(nproc)" modules_prepare
        prepared=1
      fi ;;
    *)
      echo "error=unsupported_target path=$t" >&2
      exit 1 ;;
  esac
  [[ -x $src/$t ]] || { echo "error=not_built path=$t" >&2; exit 1; }
  install -m755 "$src/$t" "$build/$t"
  echo "replaced=$t"
done

left=$(python3 "$here/scan-avx512.py" "$build")
if [[ -n $left ]]; then
  echo "error=avx512_remaining paths=$(tr '\n' ' ' <<<"$left")" >&2
  exit 1
fi

# 132 = killed by SIGILL
rc=0
"$build/tools/objtool/objtool" --help >/dev/null 2>&1 || rc=$?
if [[ $rc -eq 132 ]]; then
  echo "error=objtool_sigill" >&2
  exit 1
fi
echo "objtool_ok rc=$rc"
