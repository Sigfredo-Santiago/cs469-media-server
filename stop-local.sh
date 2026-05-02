#!/bin/bash
# Stop any locally-running media-server processes.
pkill -x media-server 2>/dev/null && echo "Stopped." || echo "No media-server processes were running."
