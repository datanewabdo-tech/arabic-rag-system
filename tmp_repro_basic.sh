#!/bin/sh
# Reproduce the two reported failing questions with the full traceback.
ask() {
    echo "================================================================"
    echo "Q: $1"
    python -m app.cli ask "$1" --roles chat_user 2>&1 | tail -40
}
ask "Show all available SSB vessels"
ask "ما أساليب الخداع البحري التي يعرضها التقرير؟"
