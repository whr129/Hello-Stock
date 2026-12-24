#!/usr/bin/env bash
# Install at DEPLOY_DIR/verify-offsite-backup with a public backup-recipient.crt.
set -Eeuo pipefail
umask 077
cd "${DEPLOY_DIR:-$HOME/news-agent}"
archive=${1:?archive required}
sums=${2:?checksum required}
revision=${3:?schema required}
[[ "$archive" == "$PWD/recovery/"news_agent_*.dump && "$sums" == "$archive.sha256" ]]
[[ "$revision" =~ ^[A-Za-z0-9_]+$ ]]
[[ -f "$archive" && ! -L "$archive" && -f backup-recipient.crt ]]
sha256sum -c "$sums" >/dev/null
queue="$PWD/recovery/offsite"
mkdir -p "$queue"
chmod 700 "$queue"
exec 8>"$queue/.lock"
flock -n 8
transfer=$(mktemp -d "$queue/transfer.XXXXXXXX")
trap 'rm -f "$transfer/pending"' EXIT
hash=$(sha256sum "$archive" | cut -d' ' -f1)
bytes=$(wc -c < "$archive" | tr -d '[:space:]')
expires=$(($(date +%s) + 300))
openssl cms -encrypt -aes-256-gcm -binary -outform DER -in "$archive" \
  -out "$transfer/archive.cms" backup-recipient.crt
printf '%s %s %s %s %s\n' "${transfer##*/}" "$hash" "$bytes" "$revision" "$expires" > "$transfer/manifest"
cp "$transfer/manifest" "$transfer/pending"
while (( $(date +%s) < expires )); do
  if [[ -f "$transfer/verified" ]] && cmp -s "$transfer/manifest" "$transfer/verified"; then
    printf 'Encrypted off-host backup verified (%s bytes)\n' "$bytes"
    exit 0
  fi
  sleep 1
done
printf 'Off-host backup was not acknowledged before timeout\n' >&2
exit 1
