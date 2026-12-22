#!/usr/bin/env bash
# Remaining frontend checks: i18n completeness, licences, production build.
set -uo pipefail
cd /mnt/d/rag-fix-arabic/frontend
N='/mnt/c/Program Files/nodejs/node.exe'
"$N" scripts/check-i18n.mjs > /tmp/fe_i18n.log 2>&1
echo "I18N_EXIT=$?"
tail -3 /tmp/fe_i18n.log
"$N" scripts/check-licenses.mjs > /tmp/fe_lic.log 2>&1
echo "LIC_EXIT=$?"
tail -3 /tmp/fe_lic.log
"$N" node_modules/vite/bin/vite.js build --logLevel warn > /tmp/fe_build.log 2>&1
echo "BUILD_EXIT=$?"
tail -5 /tmp/fe_build.log
