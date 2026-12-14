#!/usr/bin/env bash
# Create a dedicated, passphrase-less package signing key in a throwaway GNUPGHOME.
# Writes the armored secret key to <secret-out> (for
# `gh secret set PACKAGER_GPG_KEY --repo|--org ... < <secret-out>`) and the public
# key to keys/patched-drivers.asc in this repo.
#
# usage: setup-signing-key.sh '<user id>' [secret-out]
set -euo pipefail

uid=${1:?}
repo_root=$(dirname "$(dirname "$(readlink -f "$0")")")
tmp=$(mktemp -d)
secret_out=${2:-$tmp/PACKAGER_GPG_KEY.asc}
export GNUPGHOME=$tmp/gnupg
mkdir -m700 "$GNUPGHOME"

gpg --batch --passphrase '' --quick-gen-key "$uid" ed25519 sign never
fpr=$(gpg --batch --with-colons --list-secret-keys | awk -F: '/^fpr:/ { print $10; exit }')

(umask 077 && gpg --batch --armor --export-secret-keys "$fpr" >"$secret_out")
mkdir -p "$repo_root/keys"
gpg --batch --armor --export "$fpr" >"$repo_root/keys/patched-drivers.asc"

echo "fingerprint=$fpr"
echo "secret_key=$secret_out"
echo "public_key=$repo_root/keys/patched-drivers.asc"
echo "gnupghome=$GNUPGHOME"
