#!/usr/bin/env bash
# Usage: ./load_examples.sh <lang>
# lang: pt-br | en | es
# Outputs the contents of the matching examples file to stdout.
# If no lang is given, defaults to pt-br.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REFS_DIR="$SCRIPT_DIR/../references"

LANG="${1:-pt-br}"

case "$LANG" in
  pt-br|pt|pt_BR|portuguese|portugues)
    FILE="$REFS_DIR/examples-pt-br.md"
    ;;
  en|english|inglês|ingles)
    FILE="$REFS_DIR/examples-en.md"
    ;;
  es|spanish|espanhol|español|espanol)
    FILE="$REFS_DIR/examples-es.md"
    ;;
  *)
    echo "Unknown language: $LANG. Defaulting to pt-br." >&2
    FILE="$REFS_DIR/examples-pt-br.md"
    ;;
esac

if [ -f "$FILE" ]; then
  cat "$FILE"
else
  echo "Error: Examples file not found at $FILE" >&2
  exit 1
fi
