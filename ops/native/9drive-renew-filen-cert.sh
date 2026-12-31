#!/usr/bin/env bash
set -euo pipefail
umask 077
cert_dir=/etc/9drive/filen-tls
hostname=${FILEN_S3_HOST:?set the existing Filen TLS hostname}
[[ $hostname =~ ^[a-z0-9-]+(\.[a-z0-9-]+)*\.ts\.net$ ]]
stage=$(mktemp -d "$cert_dir/.staged.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT

tailscale cert --min-validity=336h --cert-file "$stage/fullchain.pem" --key-file "$stage/privkey.pem" "$hostname"
openssl x509 -in "$stage/fullchain.pem" -noout -checkhost "$hostname" -checkend 604800
if cmp -s "$stage/fullchain.pem" "$cert_dir/fullchain.pem" && cmp -s "$stage/privkey.pem" "$cert_dir/privkey.pem"; then exit 0; fi
for file in fullchain.pem privkey.pem; do
  cp -p "$cert_dir/$file" "$stage/$file.old"
  chmod 600 "$stage/$file"
  mv -Tf "$stage/$file" "$cert_dir/$file"
done
if nginx -t && systemctl reload nginx; then exit 0; fi
for file in fullchain.pem privkey.pem; do mv -Tf "$stage/$file.old" "$cert_dir/$file"; done
exit 1
