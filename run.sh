#!/bin/bash
# Stock Analyzer System - Linux/Mac Startup Script

cd "$(dirname "$0")"

echo "================================================"
echo "Stock Analyzer System v1.0"
echo "Real-time Stock Analysis Engine"
echo "================================================"
echo ""

# Check Python installation
if ! command -v python3 &> /dev/null; then
    echo "ERROR: Python 3 is not installed"
    echo "Please install Python 3.9+ from https://www.python.org/"
    exit 1
fi

python3 --version

# Check if virtual environment exists
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
    echo "Virtual environment created."
fi

# Activate virtual environment
source venv/bin/activate

# Install requirements
echo "Installing requirements..."
pip install -q -r requirements.txt
if [ $? -ne 0 ]; then
    echo "ERROR: Failed to install requirements"
    exit 1
fi

# Show menu
echo ""
echo "SELECT MODE:"
echo "  1) TEST MODE (single sync cycle, no alerts)"
echo "  2) PRODUCTION MODE (continuous 5-min sync)"
echo "  3) EXIT"
echo ""

read -p "Enter choice (1-3): " mode

case "$mode" in
    1)
        echo ""
        echo "Starting TEST MODE..."
        echo "(Will run one sync cycle and exit)"
        echo ""
        python3 main.py
        ;;
    2)
        echo ""
        echo "Starting PRODUCTION MODE..."
        echo "(Continuous 5-minute sync cycles)"
        echo "(Press Ctrl+C to stop)"
        echo ""
        python3 main.py
        ;;
    3)
        echo "Goodbye!"
        exit 0
        ;;
    *)
        echo "Invalid choice. Please run again."
        exit 1
        ;;
esac
