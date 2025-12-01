#!/bin/bash
# Build script for certbot-dns-technitium

set -e

echo "Cleaning previous builds..."
rm -rf build dist *.egg-info

echo "Creating virtual environment..."
python3 -m venv venv

echo "Activating virtual environment..."
source venv/bin/activate

echo "Upgrading pip..."
pip install --upgrade pip

echo "Installing build tools..."
pip install build twine

echo "Building package..."
python -m build

echo "Checking package..."
python -m twine check dist/*

echo ""
echo "Build complete! Files are in the dist/ directory:"
ls -lh dist/

echo ""
echo "To upload to PyPI, run:"
echo "  source venv/bin/activate"
echo "  python -m twine upload dist/*"

