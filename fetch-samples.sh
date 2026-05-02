#!/bin/bash
# Downloads a couple of royalty-free demo MP3s into music/ so the server
# has something to serve during a demo. Safe to re-run.

set -euo pipefail

mkdir -p music

download() {
  local url="$1"
  local dest="music/$2"
  if [ -s "$dest" ]; then
    echo "  $dest already present, skipping"
    return
  fi
  echo "  fetching $dest"
  curl -fsSL -o "$dest" "$url"
}

echo "Downloading sample MP3s into music/ ..."
download "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3" "SoundHelix-Song-1.mp3"
download "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-2.mp3" "SoundHelix-Song-2.mp3"
echo "Done."
