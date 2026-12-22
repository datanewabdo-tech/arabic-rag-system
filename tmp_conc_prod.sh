#!/bin/sh
# Two identical concurrent questions: the llm_cache write must not race.
Q="What does the SSB screening guide say about a sanctions match? concurrency probe 20261219"
python -m app.cli ask "$Q" --roles chat_user > /tmp/c1.log 2>&1 &
python -m app.cli ask "$Q" --roles chat_user > /tmp/c2.log 2>&1 &
wait
echo "== c1 tail =="
tail -4 /tmp/c1.log
echo "== c2 tail =="
tail -4 /tmp/c2.log
echo "== race errors =="
grep -ci "IntegrityError\|duplicate key" /tmp/c1.log /tmp/c2.log || true
