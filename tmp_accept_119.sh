#!/bin/sh
run() {
    echo "================================================================"
    echo "Q: $1 | roles: $2"
    python -m app.cli ask "$1" --roles "$2" 2>&1 | grep -v "^{" | grep -v "Loading weights" | head -16
}
run "Show all available SSB vessels" chat_user
run "Show all available SSB vessels" admin
run "Show all available SSB vessels" super_admin
run "Show all available SSB vessels page 2" chat_user
run "اعرض جميع السفن المتاحة في SSB" chat_user
run "ما أساليب الخداع البحري التي يعرضها التقرير؟" chat_user
run "What maritime deception methods does the report describe?" chat_user
run "Are there conflicting identifiers associated with a vessel?" chat_user
