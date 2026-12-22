#!/bin/sh
# Line-ending-normalised content hash of the application source in an image.
cd /app || exit 1
find app -type f | sort | while read -r f; do
    printf '%s ' "$f"
    tr -d '\015' < "$f" | sha256sum
done | sha256sum
