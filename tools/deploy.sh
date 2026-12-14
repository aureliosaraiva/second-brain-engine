#!/usr/bin/env bash
# Builds the engine image, pushes it to ECR and asks the instance to run it.
#
#   tools/deploy.sh                 # deploys the current commit
#   INSTANCE_ID=i-... ECR=<account>.dkr.ecr.<region>.amazonaws.com/personal-os-engine tools/deploy.sh
#
# INSTANCE_ID and ECR default to the outputs of the infra stack in
# terraform-awsroot (TERRAFORM_DIR). Needs AWS credentials for that account and
# a clean, pushed working tree: what runs must match a commit on the remote.
set -euo pipefail
trap 'echo "deploy.sh: failed at line $LINENO" >&2' ERR
cd "$(dirname "$0")/.."

TERRAFORM_DIR="${TERRAFORM_DIR:-../terraform-awsroot/infra}"
PLATFORM="${PLATFORM:-linux/arm64}"

# Do not trust PATH for terraform: an old 0.12 binary may come first and it does
# not know -chdir. Resolve it from inside the Terraform repository, where the
# version manager reads .tool-versions. Override with TERRAFORM=/path/to/terraform.
TERRAFORM="${TERRAFORM:-$(cd "$TERRAFORM_DIR" && (mise which terraform 2>/dev/null || asdf which terraform 2>/dev/null || command -v terraform))}"

[ -z "$(git status --porcelain)" ] || { echo "uncommitted changes: commit first"; exit 1; }
[ -z "$(git log --oneline '@{u}'..HEAD 2>/dev/null)" ] || { echo "unpushed commits: push first"; exit 1; }

output() {
  "$TERRAFORM" -chdir="$TERRAFORM_DIR" output -raw "$1" \
    || { echo "could not read '$1' from $TERRAFORM_DIR with $TERRAFORM (AWS credentials? terraform init?)" >&2; return 1; }
}
echo ">> reading stack outputs ($("$TERRAFORM" version | head -1))"
ECR="${ECR:-}"
[ -n "$ECR" ] || ECR="$(output personal_os_ecr_repository_url)"
INSTANCE_ID="${INSTANCE_ID:-}"
[ -n "$INSTANCE_ID" ] || INSTANCE_ID="$(output personal_os_instance_id)"
echo ">> $ECR on $INSTANCE_ID"
REGION="$(echo "$ECR" | cut -d. -f4)"
TAG="$(git rev-parse --short HEAD)"

echo ">> tests"
PY=compat/.claude/scripts/.venv/bin/python
for suite in server/test_*.py; do printf '   %s ' "$suite"; "$PY" "$suite" >/dev/null 2>&1 && echo ok || { echo FAILED; exit 1; }; done

echo ">> build $TAG ($PLATFORM)"
echo "$TAG" > VERSION
docker build --platform "$PLATFORM" -q -t "$ECR:$TAG" -t "$ECR:latest" .

echo ">> push"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${ECR%%/*}" >/dev/null
docker push -q "$ECR:$TAG"
docker push -q "$ECR:latest"

echo ">> deploy on $INSTANCE_ID"
COMMAND_ID="$(aws ssm send-command --region "$REGION" --instance-ids "$INSTANCE_ID" \
  --document-name AWS-RunShellScript --comment "personal-os deploy $TAG" \
  --parameters "commands=[\"personal-os-deploy $TAG\"]" --query Command.CommandId --output text)"
aws ssm wait command-executed --region "$REGION" --command-id "$COMMAND_ID" --instance-id "$INSTANCE_ID" || true
aws ssm get-command-invocation --region "$REGION" --command-id "$COMMAND_ID" --instance-id "$INSTANCE_ID" \
  --query '[Status,StandardOutputContent,StandardErrorContent]' --output text
echo "rollback: aws ssm send-command ... personal-os-deploy <previous tag>"
