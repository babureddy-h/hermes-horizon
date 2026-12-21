#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CERT_DIR="$REPO_ROOT/gateway/certs"
CERT_FILE="$CERT_DIR/dev-cert.pem"
KEY_FILE="$CERT_DIR/dev-key.pem"

FORCE=0
for arg in "$@"; do
  case "$arg" in
    --force)
      FORCE=1
      ;;
    *)
      echo "Usage: $(basename "$0") [--force]" >&2
      exit 2
      ;;
  esac
done

mkdir -p "$CERT_DIR"

if [[ ( -f "$CERT_FILE" || -f "$KEY_FILE" ) && "$FORCE" -ne 1 ]]; then
  echo "ERROR: Certificate files already exist in $CERT_DIR. Pass --force to overwrite." >&2
  exit 1
fi

openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 365 \
  -subj "/CN=horizon-gateway.local" \
  -addext "subjectAltName=DNS:horizon-gateway.local,DNS:localhost,IP:127.0.0.1" \
  -keyout "$KEY_FILE" \
  -out "$CERT_FILE" >/dev/null 2>&1

chmod 600 "$KEY_FILE"
chmod 644 "$CERT_FILE"
echo "Generated self-signed dev certificate: $CERT_FILE"
