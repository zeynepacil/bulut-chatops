#!/usr/bin/env bash
# Kullanım: REPO_URL=https://github.com/<kullanici>/<repo>.git [AUDIT_CHANNEL_ID=C0...] ./scripts/deploy.sh
set -euo pipefail

REGION="${AWS_REGION:-eu-north-1}"
STACK="${STACK_NAME:-chatops}"
BOT_PARAM="/chatops/slack-bot-token"
APP_PARAM="/chatops/slack-app-token"
: "${REPO_URL:?REPO_URL gerekli}"

# Tokenler komut satırına/geçmişe düşmesin diye gizli okunur ve SSM'de şifreli saklanır
read -r -s -p "Slack Bot Token (xoxb-...): " BOT_TOKEN; echo
read -r -s -p "Slack App Token (xapp-...): " APP_TOKEN; echo
aws ssm put-parameter --region "$REGION" --name "$BOT_PARAM" --type SecureString --value "$BOT_TOKEN" --overwrite >/dev/null
aws ssm put-parameter --region "$REGION" --name "$APP_PARAM" --type SecureString --value "$APP_TOKEN" --overwrite >/dev/null
unset BOT_TOKEN APP_TOKEN
echo "Tokenler SSM Parameter Store'a yazıldı."

VPC_ID="${VPC_ID:-$(aws ec2 describe-vpcs --region "$REGION" --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)}"
echo "VPC: $VPC_ID"

aws cloudformation deploy --region "$REGION" --stack-name "$STACK" \
  --template-file infra/cloudformation.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    VpcId="$VPC_ID" \
    RepoUrl="$REPO_URL" \
    AuditChannelId="${AUDIT_CHANNEL_ID:-}" \
    SlackBotTokenParam="$BOT_PARAM" \
    SlackAppTokenParam="$APP_PARAM"

aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs" --output table
echo "Bot ~2-3 dk içinde Slack'te çevrim içi olur. Loglar: CloudWatch > Log groups > /chatops/bot"
