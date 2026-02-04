#!/bin/bash
# Build script for guatx-code
# This builds the frontend and prepares the package for pipx install

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTEND_DIR="$SCRIPT_DIR/frontend"
BACKEND_FRONTEND_DIR="$SCRIPT_DIR/backend/frontend"

echo "=== GuatX-Code Build Script ==="

# Check if npm is available
if ! command -v npm &> /dev/null; then
    echo "Error: npm is required to build the frontend"
    echo "Install Node.js: https://nodejs.org/"
    exit 1
fi

# Build frontend
echo ""
echo "1. Building frontend..."
cd "$FRONTEND_DIR"
npm install --silent
npm run build

# Copy to backend package
echo ""
echo "2. Copying build to package..."
rm -rf "$BACKEND_FRONTEND_DIR/dist"
mkdir -p "$BACKEND_FRONTEND_DIR"
cp -r "$FRONTEND_DIR/dist" "$BACKEND_FRONTEND_DIR/"
touch "$BACKEND_FRONTEND_DIR/__init__.py"

# Clean up node_modules and cache
echo ""
echo "3. Cleaning up..."
rm -rf "$FRONTEND_DIR/node_modules"
npm cache clean --force 2>/dev/null || true

# Show result
echo ""
echo "=== Build Complete ==="
echo "Frontend built and copied to: $BACKEND_FRONTEND_DIR/dist"
echo ""
echo "To install/reinstall with pipx:"
echo "  pipx install $SCRIPT_DIR --force"
echo ""
echo "Or if already installed:"
echo "  pipx reinstall guatx-code"
