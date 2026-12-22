#!/bin/sh
set -u
echo "torch_flavor: $(cat /app/TORCH_FLAVOR)"
/app/.venv/bin/python -c 'import torch; print("torch:", torch.__version__)'
echo "localised_period_hits: $(grep -c _localised_period /app/app/ssb/query.py)"
echo "pipeline_hint_hits: $(grep -c 'available|information' /app/app/generation/pipeline.py)"
if [ -d /app/app/ssb/sample ]; then ls /app/app/ssb/sample; else echo "no_sample_dir"; fi
