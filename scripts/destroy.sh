#!/usr/bin/env bash
# Projede oluşturulan TÜM AWS kaynaklarını siler (teslimden sonra çalıştırın).
set -euo pipefail
REGION="${AWS_REGION:-eu-central-1}"
STACK="${STACK_NAME:-chatops}"

aws cloudformation delete-stack --region "$REGION" --stack-name "$STACK"
echo "Stack siliniyor, bekleniyor..."
aws cloudformation wait stack-delete-complete --region "$REGION" --stack-name "$STACK"
aws ssm delete-parameter --region "$REGION" --name /chatops/discord-token || true
echo "Tamamlandı. Kontrol: aws ec2 describe-instances --filters Name=tag:Project,Values=chatops --region $REGION"
