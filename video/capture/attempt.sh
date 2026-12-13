#!/usr/bin/env bash
# One on-camera build attempt: ./video/capture/attempt.sh <take> <request.json>
# Leaves the session open after Generate finishes, for the follow-up commands.
set -euo pipefail
cd "$(dirname "$0")/../.."
take="$1"; request="$2"
node video/capture/session.mjs "$take" "${FORMA_URL:-http://127.0.0.1:8120/}" > "var/video/$take.session.log" 2>&1 &
until [ -d "var/video/takes/$take/cmd" ]; do node -e "setTimeout(()=>{},300)"; done
node -e "const fs=require('fs');fs.writeFileSync('var/video/takes/$take/request.txt', JSON.parse(fs.readFileSync('$request','utf8')).request)"
node video/capture/send.mjs "$take" video/capture/cmd/open-create.mjs 60
node video/capture/send.mjs "$take" video/capture/cmd/paste-request.mjs 60
# A beat to read the request before Generate is clicked.
node -e "setTimeout(()=>{},3500)"
node video/capture/send.mjs "$take" video/capture/cmd/generate.mjs 590
