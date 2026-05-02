#!/bin/bash
# ----------------------------------------------------------------------------
# start-docker.sh — bring up the primary + backup servers as Docker containers
#
# This is the recommended path because it demonstrates the virtualization
# requirement of the assignment. Both containers share the host's TLS
# certificates and the music/ directory.
# ----------------------------------------------------------------------------

set -e
cd "$(dirname "$0")"

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed (or the WSL integration is not enabled)."
  echo "On WSL: enable Docker Desktop -> Settings -> Resources -> WSL Integration -> Ubuntu."
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "docker compose v2 is not available. Install it with:"
  echo "    sudo apt install -y docker-compose-v2"
  exit 1
fi

# certs must exist on the host so the Dockerfile can copy them in
for f in cert.pem key.pem ca-cert.pem; do
  if [ ! -f "$f" ]; then
    echo "Missing $f. Run ./setup.sh first."
    exit 1
  fi
done

echo "Starting primary (4433) and backup (4434) containers..."
docker compose up --build -d

echo
echo "Containers are running in the background. Check status with:"
echo "    docker compose ps"
echo
echo "Tail the combined logs with:"
echo "    docker compose logs -f"
echo
echo "Run the client in another terminal:"
echo "    ./media-client localhost 4433 4434"
echo
echo "Stop the containers with:"
echo "    ./stop-docker.sh"
