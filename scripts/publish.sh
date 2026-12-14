#!/usr/bin/env bash
# Add packages to the pacman repo stored as assets of a GitHub release, then
# delete package assets the repo db no longer references.
#
# usage: publish.sh <pkg-dir>     (*.pkg.tar.zst, signed or not)
# env:   GH_REPO, GH_TOKEN, GPGKEY (fingerprint), RELEASE_TITLE, RELEASE_NOTES,
#        REPO_NAME (default patched-drivers), RELEASE_TAG (default repo)
set -euo pipefail
shopt -s nullglob

pkgdir=$(readlink -f "$1")
repo=${REPO_NAME:-patched-drivers}
tag=${RELEASE_TAG:-repo}
: "${GPGKEY:?}"
work=$(mktemp -d)
gpg_sign=(gpg --batch --yes --detach-sign --no-armor -u "$GPGKEY")

pkgs=("$pkgdir"/*.pkg.tar.zst)
(( ${#pkgs[@]} )) || { echo "error=no_packages dir=$pkgdir" >&2; exit 1; }
for p in "${pkgs[@]}"; do
  [[ -f $p.sig ]] || "${gpg_sign[@]}" "$p"
  gpg --batch --verify "$p.sig" "$p"
  cp "$p" "$p.sig" "$work/"
done

if ! gh release view "$tag" >/dev/null 2>&1; then
  gh release create "$tag" --title "$RELEASE_TITLE" --notes "$RELEASE_NOTES" --latest=false
fi

# repo-add needs the current db so entries for packages not rebuilt now stay.
assets=$(gh release view "$tag" --json assets -q '.assets[].name')
for kind in db files; do
  if grep -qxF "$repo.$kind" <<<"$assets"; then
    gh release download "$tag" -p "$repo.$kind" -p "$repo.$kind.sig" -D "$work/dl" --clobber
    gpg --batch --verify "$work/dl/$repo.$kind.sig" "$work/dl/$repo.$kind"
    mv "$work/dl/$repo.$kind" "$work/$repo.$kind.tar.gz"
  fi
done

(
  cd "$work"
  repo-add --sign --key "$GPGKEY" "$repo.db.tar.gz" ./*.pkg.tar.zst
)

# Release assets cannot be symlinks: upload real copies under pacman's names.
up=$work/upload
mkdir -p "$up"
for kind in db files; do
  cp -L "$work/$repo.$kind.tar.gz" "$up/$repo.$kind"
  cp -L "$work/$repo.$kind.tar.gz.sig" "$up/$repo.$kind.sig"
done

for p in "${pkgs[@]}"; do
  name=$(basename "$p")
  gh release upload "$tag" --clobber "$work/$name" "$work/$name.sig"
done
gh release upload "$tag" --clobber "$up"/*

keep=$(bsdtar -xOf "$work/$repo.db.tar.gz" '*/desc' | awk '/^%FILENAME%$/ { getline; print }')
echo "db_packages=$(tr '\n' ' ' <<<"$keep")"
gh release view "$tag" --json assets -q '.assets[].name' | while IFS= read -r a; do
  case $a in
    *.pkg.tar.zst | *.pkg.tar.zst.sig)
      if ! grep -qxF "${a%.sig}" <<<"$keep"; then
        gh release delete-asset "$tag" "$a" -y
        echo "deleted=$a"
      fi ;;
  esac
done
