#!/usr/bin/env bash
# Generate the launchd plist from the template (filling in this checkout's path)
# and load it. Runs `src.brief --email` daily at 12:00 local.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$HERE/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.stravamarathoncoach.daily.plist"

mkdir -p "$PROJECT_DIR/logs" "$HOME/Library/LaunchAgents"
sed "s|__PROJECT_DIR__|$PROJECT_DIR|g" \
    "$HERE/com.stravamarathoncoach.daily.plist.template" > "$PLIST"

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load -w "$PLIST"

echo "Installed and loaded: $PLIST"
echo "Runs daily at 12:00. Logs: $PROJECT_DIR/logs/daily.log"
echo "To stop: launchctl unload \"$PLIST\""
