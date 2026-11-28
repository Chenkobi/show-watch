#!/bin/sh
# Show Watch 2.4 (עדכון 7) — גילוי מבנה מפת המושבים של קומי (חד-פעמי)
cd "$(dirname "$0")"
mkdir -p discover-out
sudo docker run --rm -v "$PWD/discover.py:/discover.py:ro" -v "$PWD/discover-out:/out" \
  mcr.microsoft.com/playwright/python:v1.48.0-jammy \
  sh -c "pip install -q playwright==1.48.0 && python /discover.py $1"
sudo chown -R "$(id -u):$(id -g)" discover-out
tar -czf discover-out.tar.gz discover-out
echo "מוכן: discover-out.tar.gz"
