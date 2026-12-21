#!/usr/bin/env bash
# Bot sunucusunu yeniden başlatır. Konteyner (--restart unless-stopped) kendiliğinden açılır.
# Demo makineleri ise Slack'ten /vm-start ile başlatılabilir.
set -euo pipefail
REGION="${AWS_REGION:-eu-north-1}"
BOT_ID=$(aws ec2 describe-instances --region "$REGION" \
  --filters Name=tag:Name,Values=chatops-bot-host Name=instance-state-name,Values=stopped,running \
  --query 'Reservations[0].Instances[0].InstanceId' --output text)
aws ec2 start-instances --region "$REGION" --instance-ids "$BOT_ID" >/dev/null
aws ec2 wait instance-running --region "$REGION" --instance-ids "$BOT_ID"
echo "Bot sunucusu çalışıyor ($BOT_ID). ~1 dk içinde Slack'te çevrim içi olur."
