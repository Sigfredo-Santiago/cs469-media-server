#!/bin/bash
# ----------------------------------------------------------------------------
# start-local.sh — start the primary and backup media servers in the background
#
# Both processes detach from the current terminal, write logs to
# server-primary.log and server-backup.log, and survive when the terminal
# closes. The script returns immediately; check the log files to confirm
# the servers came up.
# ----------------------------------------------------------------------------

set -e
cd "$(dirname "$0")"

# Refuse to run if the binaries are not built
if [ ! -x ./media-server ]; then
  echo "media-server binary not found. Run ./setup.sh first."
  exit 1
fi

# Refuse to run if the certs are missing
for f in cert.pem key.pem ca-cert.pem; do
  if [ ! -f "$f" ]; then
    echo "Missing certificate file: $f. Run ./setup.sh first."
    exit 1
  fi
done

# Stop any old instances so the ports are free
pkill -x media-server 2>/dev/null || true
sleep 0.5

# Start fresh
rm -f server-primary.log server-backup.log
nohup ./media-server 4433 > server-primary.log 2>&1 &
PRIM_PID=$!
disown $PRIM_PID

nohup ./media-server 4434 > server-backup.log 2>&1 &
BACK_PID=$!
disown $BACK_PID

sleep 1

echo "Primary server started:  PID $PRIM_PID  (port 4433, log: server-primary.log)"
echo "Backup  server started:  PID $BACK_PID  (port 4434, log: server-backup.log)"
echo
echo "Run the client in another terminal:"
echo "    ./media-client localhost 4433 4434"
echo
echo "Stop the servers with:"
echo "    ./stop-local.sh"
