#!/usr/bin/env bash
set -euo pipefail

# Overridable via environment, e.g. FINALLY_PORT=8010 ./scripts/start_mac.sh
CONTAINER_NAME="${FINALLY_CONTAINER:-finally}"
IMAGE_NAME="${FINALLY_IMAGE:-finally}"
VOLUME_NAME="${FINALLY_VOLUME:-finally-data}"
PORT="${FINALLY_PORT:-8000}"

cd "$(dirname "$0")/.."

# Build if image doesn't exist or --build flag passed
if [[ "${1:-}" == "--build" ]] || ! docker image inspect "$IMAGE_NAME" &>/dev/null; then
    echo "Building image..."
    docker build -t "$IMAGE_NAME" .
fi

# Stop existing container if running (idempotent)
docker rm -f "$CONTAINER_NAME" &>/dev/null || true

# Run container
docker run -d \
    --name "$CONTAINER_NAME" \
    -p "$PORT:8000" \
    -v "$VOLUME_NAME:/app/db" \
    --env-file .env \
    "$IMAGE_NAME"

echo "FinAlly running at http://localhost:$PORT"

# Open a browser if we can; never fail the script over it. On Linux `open`
# is often openvt, so only use it on macOS.
if [[ "$(uname)" == "Darwin" ]]; then
    open "http://localhost:$PORT" || true
elif command -v xdg-open &>/dev/null; then
    xdg-open "http://localhost:$PORT" &>/dev/null || true
fi
