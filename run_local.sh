#!/usr/bin/env bash
# Run the dashboard locally on macOS: ./run_local.sh
# Assumes .venv exists (see README "Run locally" > macOS). Override the
# connections.toml entry with SNOWFLAKE_DEFAULT_CONNECTION_NAME if yours differs.
set -euo pipefail
cd "$(dirname "$0")"
export SNOWFLAKE_DEFAULT_CONNECTION_NAME="${SNOWFLAKE_DEFAULT_CONNECTION_NAME:-rea28857-fanatics_collectibles_prod}"
exec .venv/bin/python -m streamlit run streamlit_app.py \
  --server.headless true --browser.gatherUsageStats false "$@"
