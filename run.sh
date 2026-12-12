#!/bin/bash
set -e
echo "⚡ AgentOS v4 — Setup"
[ ! -d venv ] && python3 -m venv venv
source venv/bin/activate
pip install -q -r requirements.txt
mkdir -p workspace data memory
set -a; source .env 2>/dev/null; set +a
echo "🚀 Starting at http://localhost:5000"
gunicorn app:app --bind 0.0.0.0:5000 --timeout 0 --workers 1 --threads 4 --log-level info
