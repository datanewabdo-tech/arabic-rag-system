#!/bin/sh
# Post-deployment smoke tests against the DEPLOYED image (/app), no code overlay.
cd /tmp/ssb_code2/eval
export PYTHONUNBUFFERED=1
unset PYTHONPATH
echo "===== DEPLOYED SSB EVAL"
cd /tmp/ssb_code2/eval/ssb
python run_ssb_eval.py --dataset questions.jsonl --label deployed
echo "===== DEPLOYED LIVE 24"
cd /tmp/ssb_code2/eval
python live_eval.py --dataset live_dataset.jsonl --label deployed_24 --out /tmp/deployed_24.json || true
echo "===== DONE"
