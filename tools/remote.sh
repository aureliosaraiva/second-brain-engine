#!/usr/bin/env bash
# Day-to-day operations on the remote server: secrets and approved connections.
#
#   tools/remote.sh token-rotate   [workspace]         new server token, then reload
#   tools/remote.sh token-copy     [workspace]         server token to the clipboard
#   tools/remote.sh telegram       [workspace]         asks for the bot token, then reload
#   tools/remote.sh deploy-key     <private key file> [workspace]   vault deploy key, then reload
#   tools/remote.sh reload                             the instance reads the secrets again and recreates the containers
#   tools/remote.sh restart        [workspace]         restarts the engine container(s); no workspace: all of them
#   tools/remote.sh connections    [workspace]         clients approved through OAuth
#   tools/remote.sh disconnect     <client id> [workspace]
#
# The workspace defaults to "personal". Secret values go from where they are
# produced straight to the Parameter Store: none is printed, none is passed on
# a command line of this script. Needs AWS credentials for the account.
set -euo pipefail
trap 'echo "remote.sh: failed at line $LINENO" >&2' ERR
cd "$(dirname "$0")/.."
source tools/common.sh

ACTION="${1:-}"
[ -n "$ACTION" ] || { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
shift

REGION="$(output personal_os_ecr_repository_url | cut -d. -f4)"

put() { # put <workspace> <NAME> <value source: a file:// path or "-" for stdin>
  local name="/personal-os/$1/$2"
  if [ "$3" = "-" ]; then
    local holder; holder="$(mktemp)"; chmod 600 "$holder"
    cat > "$holder"
    aws ssm put-parameter --region "$REGION" --name "$name" --type SecureString --overwrite --value "file://$holder" >/dev/null \
      || { rm -f "$holder"; return 1; }
    rm -f "$holder"
  else
    aws ssm put-parameter --region "$REGION" --name "$name" --type SecureString --overwrite --value "$3" >/dev/null
  fi
  echo ">> $name updated"
}

token() { aws ssm get-parameter --region "$REGION" --with-decryption --name "/personal-os/$1/TOKEN" --query Parameter.Value --output text; }

endpoint() { output personal_os_endpoints -json | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'].removesuffix('/mcp'))"; }

reload() {
  local instance command
  instance="$(output personal_os_instance_id)"
  echo ">> reload on $instance"
  # Only the installed launcher is used: it runs the CURRENT boot script. The copy
  # cloud-init keeps from the first boot may be older and would drop newer settings.
  command="$(aws ssm send-command --region "$REGION" --instance-ids "$instance" \
    --document-name AWS-RunShellScript --comment "personal-os reload" \
    --parameters 'commands=["test -x /usr/local/bin/personal-os-bootstrap || { echo the boot script is not installed as a service on this instance: apply the Terraform stack and run the boot script once; exit 1; }","/usr/local/bin/personal-os-bootstrap | tail -15"]' \
    --query Command.CommandId --output text)"
  aws ssm wait command-executed --region "$REGION" --command-id "$command" --instance-id "$instance" || true
  aws ssm get-command-invocation --region "$REGION" --command-id "$command" --instance-id "$instance" \
    --query '[Status,StandardOutputContent,StandardErrorContent]' --output text
}

call() { # call <workspace> <curl args...>: the token goes through a private config file, not the command line
  local ws="$1"; shift
  local config; config="$(mktemp)"; chmod 600 "$config"
  printf 'header = "Authorization: Bearer %s"\n' "$(token "$ws")" > "$config"
  curl -sS --config "$config" "$@" || { rm -f "$config"; return 1; }
  rm -f "$config"
}

case "$ACTION" in
  token-rotate)
    WS="${1:-personal}"
    python3 -c 'import secrets; print(secrets.token_urlsafe(36), end="")' | put "$WS" TOKEN -
    reload
    echo "Clients that send the token in a header need the new one (tools/remote.sh token-copy)."
    echo "Clients approved through OAuth stay connected; remove them with: tools/remote.sh disconnect <client id>"
    ;;
  token-copy)
    WS="${1:-personal}"
    command -v pbcopy >/dev/null || { echo "pbcopy not found: this command is for macOS"; exit 1; }
    token "$WS" | tr -d '\n' | pbcopy
    echo ">> token of $WS copied to the clipboard"
    ;;
  telegram)
    WS="${1:-personal}"
    read -rsp "Telegram bot token: " BOT; echo
    [ -n "$BOT" ] || { echo "empty: nothing changed"; exit 1; }
    printf '%s' "$BOT" | put "$WS" TELEGRAM_BOT -
    unset BOT
    reload
    echo "The chat still has to be linked on this server: notify_link_begin, then notify_link_confirm."
    ;;
  deploy-key)
    KEY="${1:-}"; WS="${2:-personal}"
    [ -f "$KEY" ] || { echo "usage: tools/remote.sh deploy-key <private key file> [workspace]"; exit 2; }
    head -1 "$KEY" | grep -q "PRIVATE KEY" || { echo "$KEY does not look like a private key"; exit 1; }
    put "$WS" DEPLOY_KEY "file://$(cd "$(dirname "$KEY")" && pwd)/$(basename "$KEY")"
    reload
    echo "The public half ($KEY.pub) must be a deploy key with write access on the vault repository."
    ;;
  reload)
    reload
    ;;
  restart)
    WS="${1:-}"
    [ -z "$WS" ] || [[ "$WS" =~ ^[a-z0-9-]+$ ]] || { echo "invalid workspace: $WS"; exit 2; }
    INSTANCE="$(output personal_os_instance_id)"
    if [ -n "$WS" ]; then TARGET="engine-$WS"; else TARGET='$(docker ps -a --format {{.Names}} | grep ^engine-)'; fi
    echo ">> restart ${WS:-all engines} on $INSTANCE"
    COMMAND="$(aws ssm send-command --region "$REGION" --instance-ids "$INSTANCE" \
      --document-name AWS-RunShellScript --comment "personal-os restart ${WS:-all}" \
      --parameters "commands=[\"docker restart $TARGET\",\"docker ps --format '{{.Names}}\\t{{.Status}}'\"]" \
      --query Command.CommandId --output text)"
    aws ssm wait command-executed --region "$REGION" --command-id "$COMMAND" --instance-id "$INSTANCE" || true
    aws ssm get-command-invocation --region "$REGION" --command-id "$COMMAND" --instance-id "$INSTANCE" \
      --query '[Status,StandardOutputContent,StandardErrorContent]' --output text
    ;;
  connections)
    WS="${1:-personal}"
    call "$WS" "$(endpoint "$WS")/oauth/clients" | python3 -c '
import json, sys, time
rows = json.load(sys.stdin)
if not rows: print("no client approved through OAuth")
for r in rows:
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["approved_at"]))
    state = "active" if r["active"] else "expired"
    print(r["client_id"], when, state, r["name"] or "(no name)", sep="  ")'
    ;;
  disconnect)
    CLIENT="${1:-}"; WS="${2:-personal}"
    [ -n "$CLIENT" ] || { echo "usage: tools/remote.sh disconnect <client id> [workspace]"; exit 2; }
    call "$WS" -X POST -G --data-urlencode "client_id=$CLIENT" "$(endpoint "$WS")/oauth/revoke"; echo
    ;;
  *)
    echo "unknown action: $ACTION"; sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2
    ;;
esac
