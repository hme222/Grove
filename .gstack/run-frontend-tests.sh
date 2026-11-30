#!/bin/sh
# Runs the frontend (Jest) tests related to the given repo-root-relative files.
# Used as the pregate runner in .gstack/pregate.json. Files outside grove-frontend are ignored.
cd "$(dirname "$0")/../grove-frontend" || exit 2
files=""
for f in "$@"; do
  case "$f" in
    grove-frontend/*) files="$files ${f#grove-frontend/}" ;;
  esac
done
[ -z "$files" ] && { echo "No frontend files to test."; exit 0; }
CI=true exec npx craco test --watchAll=false --findRelatedTests $files
