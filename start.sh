#!/bin/bash

# Exit on error
set -e

echo "Starting Intrinsic Pro v3.0..."

# Clean up any existing processes on ports 8000 and 3000
echo "Cleaning up any existing processes on ports 8000 and 3000..."
fuser -k 8000/tcp 2>/dev/null || true
fuser -k 3000/tcp 2>/dev/null || true
sleep 1

# Ensure we are in the project root
cd "$(dirname "$0")"
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi
source venv/bin/activate

HOST="${HOST:-127.0.0.1}"

# Start Backend
echo "Starting Backend (uvicorn) on ${HOST}:8000..."
uvicorn app.main:app --host "${HOST}" --port 8000 &
BACKEND_PID=$!

# Start Frontend
echo "Starting Frontend on ${HOST}:3000..."
cd frontend
HOST="${HOST}" python3 ../scripts/serve_frontend.py 3000 &
FRONTEND_PID=$!

echo ""
echo "====================================================="
echo "Application started successfully!"
echo "Backend API is running at http://localhost:8000"
echo "Frontend Dashboard is running at http://localhost:3000"
echo "Press Ctrl+C to stop both servers."
echo "====================================================="
echo ""

# Trap Ctrl+C to kill both background processes
trap "echo -e '\nStopping servers...'; kill $BACKEND_PID $FRONTEND_PID; exit 0" SIGINT SIGTERM

# Wait for both processes
wait $BACKEND_PID
wait $FRONTEND_PID
