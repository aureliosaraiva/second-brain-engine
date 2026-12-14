#!/usr/bin/env bash
# Checks the remote server from the outside: health, authentication and the smoke test.
#
#   tools/verify.sh              # every workspace in the stack (personal, work)
#   tools/verify.sh <workspace>  # only that one
#
# Reads the endpoint from the infra stack and the token from the Parameter Store.
# The token is written to a private temporary file and removed on exit; it is
# never printed.
set -euo pipefail
cd "$(dirname "$0")/.."
source tools/common.sh

ENDPOINTS="$(output personal_os_endpoints -json)"
REGION="$(output personal_os_ecr_repository_url | cut -d. -f4)"
endpoint() { python3 -c "import json,sys; print(json.load(sys.stdin)[sys.argv[1]])" "$1" <<<"$ENDPOINTS"; }

if [ $# -gt 0 ]; then
  WORKSPACES=("$@")
else
  read -r -a WORKSPACES <<<"$(python3 -c "import json,sys; print(' '.join(sorted(json.load(sys.stdin))))" <<<"$ENDPOINTS")"
fi

# Runs in a subshell: the CA, the token file and the traps stay with one workspace.
verify_one() (
  set -euo pipefail
  trap 'echo "verify.sh [$WORKSPACE]: failed at line $LINENO" >&2' ERR
  WORKSPACE="$1"
  ENDPOINT="$(endpoint "$WORKSPACE")"
  BASE="${ENDPOINT%/mcp}"

  # On a network that inspects TLS, Python needs the gateway's CA (curl uses the system store).
  EXTRA_CA="../runtime/$WORKSPACE/extra-ca.pem"
  if [ -z "${SSL_CERT_FILE:-}" ] && [ -f "$EXTRA_CA" ]; then export SSL_CERT_FILE="$(cd "$(dirname "$EXTRA_CA")" && pwd)/extra-ca.pem"; fi

  echo ">> [$WORKSPACE] $BASE"
  printf '   waiting for the server '
  for _ in $(seq 1 40); do
    [ "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/healthz" || true)" = "200" ] && { echo "up"; break; }
    printf '.'; sleep 5
  done
  [ "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/healthz")" = "200" ] || { echo; echo "   the server does not answer /healthz"; exit 1; }

  CODE="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/mcp")"
  [ "$CODE" = "401" ] || { echo "   /mcp without a token answered $CODE, expected 401: authentication is NOT on"; exit 1; }
  echo "   /mcp without a token: 401"
  if [ "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/.well-known/oauth-protected-resource/mcp")" = "200" ]; then
    ISSUER="$(curl -s "$BASE/.well-known/oauth-authorization-server" | python3 -c 'import json,sys; print(json.load(sys.stdin)["issuer"])')"
    [ "$ISSUER" = "$BASE" ] || { echo "   oauth: the issuer is $ISSUER, expected $BASE (PERSONAL_OS_PUBLIC_URL is wrong)"; exit 1; }
    echo "   oauth: on, issuer $ISSUER"
  else
    echo "   oauth: off (PERSONAL_OS_PUBLIC_URL is not set on the server)"
  fi

  TOKEN_FILE="$(mktemp)"
  trap 'rm -f "$TOKEN_FILE"' EXIT
  chmod 600 "$TOKEN_FILE"
  printf 'PERSONAL_OS_TOKEN=%s\n' "$(aws ssm get-parameter --region "$REGION" --with-decryption \
    --name "/personal-os/$WORKSPACE/TOKEN" --query Parameter.Value --output text)" > "$TOKEN_FILE"

  echo ">> [$WORKSPACE] smoke test"
  SMOKE_RC=0
  SMOKE="$(compat/.claude/scripts/.venv/bin/python server/smoke_test.py "$BASE" "$TOKEN_FILE")" || SMOKE_RC=$?
  grep -E "FAIL|workspace:|passed:" <<<"$SMOKE" || { echo "   the smoke test did not run"; exit 1; }
  exit "$SMOKE_RC"
)

FAILED=()
for ws in "${WORKSPACES[@]}"; do
  set +e; verify_one "$ws"; rc=$?; set -e
  [ "$rc" -eq 0 ] || FAILED+=("$ws")
  echo
done
if [ ${#FAILED[@]} -gt 0 ]; then echo "verify.sh: FAILED for ${FAILED[*]}"; exit 1; fi
echo "verify.sh: ok for ${WORKSPACES[*]}"
