#!/bin/bash
# ----------------------------------------------------------------------------
# verify.sh — run the full automated test suite and produce a PDF report
#
# Tests every assignment requirement against the real binaries and the real
# server. Writes a timestamped PDF to the current directory and prints the
# pass/fail summary to the terminal.
# ----------------------------------------------------------------------------

set -e
cd "$(dirname "$0")"

if [ ! -x ./media-server ] || [ ! -x ./media-client ] || [ ! -x ./playaudio ]; then
  echo "Binaries missing. Run ./setup.sh first."
  exit 1
fi

if [ ! -f ca-cert.pem ] || [ ! -f client-cert.pem ]; then
  echo "Certificates missing. Run ./setup.sh first."
  exit 1
fi

python3 test-all-requirements.py "$@"
