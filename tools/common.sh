# Shared by the tools: where the infrastructure stack is and how to read its outputs.
# Sourced, not executed.

TERRAFORM_DIR="${TERRAFORM_DIR:-../terraform-awsroot/infra}"

# Do not trust PATH for terraform: an old 0.12 binary may come first and it does
# not know -chdir. Resolve it from inside the Terraform repository, where the
# version manager reads .tool-versions. Override with TERRAFORM=/path/to/terraform.
TERRAFORM="${TERRAFORM:-$(cd "$TERRAFORM_DIR" && (mise which terraform 2>/dev/null || asdf which terraform 2>/dev/null || command -v terraform))}"

output() {
  "$TERRAFORM" -chdir="$TERRAFORM_DIR" output "${2:--raw}" "$1" \
    || { echo "could not read '$1' from $TERRAFORM_DIR with $TERRAFORM (AWS credentials? terraform init?)" >&2; return 1; }
}
