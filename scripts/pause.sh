#!/usr/bin/env bash
# Projenin tüm EC2 makinelerini durdurur (çalışılmayan saatlerde maliyeti düşürmek için).
# Durdurulmuş makine için işlem ücreti alınmaz; yalnızca disk (EBS) ücreti sürer.
set -euo pipefail
REGION="${AWS_REGION:-eu-north-1}"
IDS=($(aws ec2 describe-instances --region "$REGION" \
  --filters Name=tag:Project,Values=chatops Name=instance-state-name,Values=running,pending \
  --query 'Reservations[].Instances[].InstanceId' --output text))
if [ ${#IDS[@]} -eq 0 ]; then echo "Çalışan makine yok."; exit 0; fi
aws ec2 stop-instances --region "$REGION" --instance-ids "${IDS[@]}" >/dev/null
aws ec2 wait instance-stopped --region "$REGION" --instance-ids "${IDS[@]}"
echo "Durduruldu: ${IDS[*]}"
