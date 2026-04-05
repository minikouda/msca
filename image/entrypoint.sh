#!/bin/bash
set -e

./start_all.sh
./novnc_startup.sh

python http_server.py > /tmp/server_logs.txt 2>&1 &

# Pre-launch Firefox so it's ready when the agent starts (avoids slow cold-start)
# Could be discard if the agent is expected to launch Firefox itself, but this ensures it's ready to go immediately
# Only for a better user experience and demonstration, not strictly necessary for functionality
DISPLAY=:${DISPLAY_NUM} firefox-esr --new-window "about:blank" > /tmp/firefox.log 2>&1 &

# Wait for Firefox to finish initializing before signalling ready
sleep 5

echo "✨ Computer Use Worker Environment is ready!"

# Keep the container running
tail -f /dev/null
