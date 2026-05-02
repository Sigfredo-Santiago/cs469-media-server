#!/bin/bash
# ----------------------------------------------------------------------------
# setup.sh — one-shot setup for the CS469 media server project
#
# What this does, in order:
#   1. Checks that the required system packages are installed
#   2. Generates a fresh CA, server cert, and client cert (via gen-certs.sh)
#   3. Downloads a couple of royalty-free MP3s into music/  (via fetch-samples.sh)
#   4. Builds the three binaries: media-server, media-client, playaudio
#
# After this script finishes, you are ready to start the servers
# (./start-local.sh or ./start-docker.sh) and run the client.
# ----------------------------------------------------------------------------

set -e

cd "$(dirname "$0")"

echo "=========================================================================="
echo " CS469 Media Server Project — setup"
echo "=========================================================================="

# ---- 1. dependency check -------------------------------------------------
echo
echo "[1/4]  Checking dependencies..."

missing=()
for tool in gcc make openssl curl; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    missing+=("$tool")
  fi
done

# mpg123 is only needed for the play command; treat as a soft dependency
if ! command -v mpg123 >/dev/null 2>&1; then
  echo "  note: mpg123 is not installed. The 'play' command will not work,"
  echo "        but everything else will. Install with: sudo apt install mpg123"
fi

# OpenSSL development headers (libssl-dev) are needed for compilation
if ! pkg-config --exists openssl 2>/dev/null && ! [ -f /usr/include/openssl/ssl.h ]; then
  missing+=("libssl-dev")
fi

if [ ${#missing[@]} -gt 0 ]; then
  echo
  echo "  ERROR: missing required packages: ${missing[*]}"
  echo "  Install them with:"
  echo "      sudo apt install -y ${missing[*]}"
  exit 1
fi
echo "  All required tools present."

# ---- 2. certificates ---------------------------------------------------
echo
echo "[2/4]  Generating TLS certificates..."

if [ -f cert.pem ] && [ -f key.pem ] && [ -f ca-cert.pem ] \
   && [ -f client-cert.pem ] && [ -f client-key.pem ]; then
  echo "  Certificates already exist. Skipping. (Delete *.pem to force regenerate.)"
else
  ./gen-certs.sh > /tmp/gen-certs.log 2>&1
  echo "  Done. Six PEM files created: ca-*, cert/key, client-cert/key."
fi

# ---- 3. sample music ---------------------------------------------------
echo
echo "[3/4]  Downloading sample MP3s..."
./fetch-samples.sh

# ---- 4. build -----------------------------------------------------------
echo
echo "[4/4]  Building binaries..."
make

echo
echo "=========================================================================="
echo " Setup complete."
echo "=========================================================================="
echo
echo "  Next steps — pick one path:"
echo "    Local:   ./start-local.sh    (two servers in the background)"
echo "    Docker:  ./start-docker.sh   (two containers via docker compose)"
echo
echo "  Then in another terminal, run the client:"
echo "      ./media-client localhost 4433 4434"
echo
echo "  See README.md for a full walkthrough including a worked example."
echo
