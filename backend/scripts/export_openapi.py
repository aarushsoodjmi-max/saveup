"""Writes the OpenAPI schema to the given path without starting a server.

Usage (from backend/): python -m scripts.export_openapi openapi.json
"""

import json
import os
import sys

# Building the schema never connects, but Settings requires these to be set.
os.environ.setdefault("DATABASE_URL", "mysql+pymysql://unused:unused@localhost:3306/unused")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from app.main import app

with open(sys.argv[1] if len(sys.argv) > 1 else "openapi.json", "w", encoding="utf-8") as handle:
    json.dump(app.openapi(), handle, indent=2, sort_keys=True)
