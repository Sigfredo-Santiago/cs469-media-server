#!/bin/bash
# Generates CA, server, and client certificates for mutual TLS authentication.
# Run this once before starting the server and client.

set -euo pipefail

echo "=== Generating CA certificate ==="
openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout ca-key.pem -out ca-cert.pem \
  -days 365 -subj "/CN=MediaServerCA"

echo "=== Generating server certificate ==="
openssl req -newkey rsa:2048 -nodes \
  -keyout key.pem -out server-req.pem \
  -subj "/CN=MediaServer"

openssl x509 -req -in server-req.pem \
  -CA ca-cert.pem -CAkey ca-key.pem -CAcreateserial \
  -out cert.pem -days 365

echo "=== Generating client certificate ==="
openssl req -newkey rsa:2048 -nodes \
  -keyout client-key.pem -out client-req.pem \
  -subj "/CN=MediaClient"

openssl x509 -req -in client-req.pem \
  -CA ca-cert.pem -CAkey ca-key.pem -CAcreateserial \
  -out client-cert.pem -days 365

# clean up intermediate request/serial files
rm -f server-req.pem client-req.pem ca-cert.srl

echo ""
echo "=== Done ==="
echo "Server files: cert.pem, key.pem, ca-cert.pem"
echo "Client files: client-cert.pem, client-key.pem, ca-cert.pem"
