#!/usr/bin/env bash
# Kullanım: REPO_URL=https://github.com/<kullanici>/<repo>.git GUILD_ID=... BUDGET_EMAIL=... ./scripts/deploy.sh
set -euo pipefail

REGION="${AWS_REGION:-eu-central-1}"
STACK="${STACK_NAME:-chatops}"
PARAM="/chatops/discord-token"
: "${REPO_URL:?REPO_URL gerekli}"
: "${GUILD_ID:?GUILD_ID gerekli}"
: "${BUDGET_EMAIL:?BUDGET_EMAIL gerekli}"

# Token komut satırına/geçmişe düşmesin diye gizli okunur ve SSM'de şifreli saklanır
read -r -s -p "Discord bot tokeni: " TOKEN; echo
aws ssm put-parameter --region "$REGION" --name "$PARAM" --type SecureString \
  --value "$TOKEN" --overwrite >/dev/null
unset TOKEN
echo "Token SSM Parameter Store'a yazıldı ($PARAM)"

aws cloudformation deploy --region "$REGION" --stack-name "$STACK" \
  --template-file infra/cloudformation.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    RepoUrl="$REPO_URL" \
    DiscordGuildId="$GUILD_ID" \
    AuditChannelId="${AUDIT_CHANNEL_ID:-}" \
    DiscordTokenParam="$PARAM" \
    BudgetEmail="$BUDGET_EMAIL"

aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs" --output table
echo "Bot ~2-3 dk içinde Discord'da çevrim içi olur. Loglar: CloudWatch > Log groups > /chatops/bot"
