#!/bin/sh
# Post-deployment functional probes against the deployed 1.0.18 environment.
ask() {
    echo "================================================================"
    echo "Q: $1"
    python -m app.cli ask "$1" --roles "$2" 2>&1 | grep -E "route=|^[A-Za-z]|^[[:space:]]|^ *\[[0-9]+\]|السرعة|السفينة|لم يتم|لا توجد|حدث|Cause|INSUFFICIENT|POSSIBLE|observations/news" | grep -v "^{" | head -12
}
ask "How many AIS fixes are recorded for MSC LEA II?" chat_user
ask "كم عدد نقاط AIS المسجلة للسفينة MSC LEA II؟" chat_user
ask "Which vessels were observed near each other?" chat_user
ask "Which MMSI belongs to the vessel named in this news item?" chat_user
ask "What caused the AIS gap of MSC LEA II?" chat_user
ask "How many news records are in the original SSB system?" chat_user
ask "How many AIS fixes are recorded for MSC LEA II?" ssb
