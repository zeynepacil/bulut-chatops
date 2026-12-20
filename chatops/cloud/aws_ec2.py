"""AWS EC2 sağlayıcısı (boto3).

Güvenlik: Bot yalnızca `ChatOps=true` etiketli makineleri yönetir. Etiketsiz bir
makineye (ör. botun kendi sunucusu) komut gelirse NotManagedError fırlatılır.
Aynı kural IAM politikasında da var (infra/cloudformation.yaml), yani kodda bir
hata olsa bile AWS isteği reddeder (derinlemesine savunma).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError, WaiterError

from .base import CloudError, Instance, InstanceNotFound, NotManagedError, StateChange

log = logging.getLogger(__name__)

ACTIVE_STATES = ["pending", "running", "stopping", "stopped"]
WAITERS = {"running": "instance_running", "stopped": "instance_stopped"}


class AwsEc2Provider:
    name = "aws"

    def __init__(
        self,
        region: str,
        tag_key: str = "ChatOps",
        tag_value: str = "true",
        ec2_client: Any = None,
        cloudwatch_client: Any = None,
    ) -> None:
        self.region = region
        self.tag_key = tag_key
        self.tag_value = tag_value
        self._ec2 = ec2_client or boto3.client("ec2", region_name=region)
        self._cw = cloudwatch_client or boto3.client("cloudwatch", region_name=region)

    # ---- yardımcılar ---------------------------------------------------
    @staticmethod
    def _tags(raw: Dict) -> Dict[str, str]:
        return {t["Key"]: t["Value"] for t in raw.get("Tags", [])}

    def _is_managed(self, raw: Dict) -> bool:
        return self._tags(raw).get(self.tag_key, "").lower() == self.tag_value.lower()

    def _to_instance(self, raw: Dict) -> Instance:
        return Instance(
            id=raw["InstanceId"],
            name=self._tags(raw).get("Name", ""),
            state=raw["State"]["Name"],
            instance_type=raw.get("InstanceType", "?"),
            public_ip=raw.get("PublicIpAddress"),
            private_ip=raw.get("PrivateIpAddress"),
            launch_time=raw.get("LaunchTime"),
            zone=raw.get("Placement", {}).get("AvailabilityZone"),
        )

    def _describe(self, **kwargs: Any) -> List[Dict]:
        found: List[Dict] = []
        try:
            for page in self._ec2.get_paginator("describe_instances").paginate(**kwargs):
                for reservation in page["Reservations"]:
                    found.extend(reservation["Instances"])
        except ClientError as e:
            code = e.response["Error"]["Code"]
            if code.startswith("InvalidInstanceID"):
                raise InstanceNotFound(str(kwargs.get("InstanceIds", ""))) from e
            raise CloudError(f"AWS hatası ({code}): {e.response['Error'].get('Message', '')}") from e
        except BotoCoreError as e:
            raise CloudError(f"AWS'ye ulaşılamadı: {e}") from e
        return found

    def _call(self, fn: Any, **kwargs: Any) -> Dict:
        try:
            return fn(**kwargs)
        except ClientError as e:
            err = e.response["Error"]
            raise CloudError(f"AWS hatası ({err['Code']}): {err.get('Message', '')}") from e
        except BotoCoreError as e:
            raise CloudError(f"AWS'ye ulaşılamadı: {e}") from e

    def _resolve(self, ref: str) -> Dict:
        """Instance ID'si ya da Name etiketiyle makineyi bulur ve yönetilebilir mi kontrol eder."""
        ref = (ref or "").strip()
        if not ref:
            raise InstanceNotFound("(boş)")
        if ref.startswith("i-"):
            raws = self._describe(InstanceIds=[ref])
        else:
            raws = self._describe(
                Filters=[
                    {"Name": "tag:Name", "Values": [ref]},
                    {"Name": "instance-state-name", "Values": ACTIVE_STATES},
                ]
            )
        raws = [r for r in raws if r["State"]["Name"] in ACTIVE_STATES]
        if not raws:
            raise InstanceNotFound(ref)
        if len(raws) > 1:
            raise CloudError(f"`{ref}` adında birden fazla makine var, instance ID kullanın.")
        raw = raws[0]
        if not self._is_managed(raw):
            raise NotManagedError(ref)
        return raw

    # ---- CloudProvider arayüzü ----------------------------------------
    def list_instances(self) -> List[Instance]:
        raws = self._describe(
            Filters=[
                {"Name": f"tag:{self.tag_key}", "Values": [self.tag_value]},
                {"Name": "instance-state-name", "Values": ACTIVE_STATES},
            ]
        )
        return sorted((self._to_instance(r) for r in raws), key=lambda i: i.label)

    def get_instance(self, ref: str) -> Instance:
        return self._to_instance(self._resolve(ref))

    def start(self, ref: str) -> StateChange:
        inst = self.get_instance(ref)
        resp = self._call(self._ec2.start_instances, InstanceIds=[inst.id])
        s = resp["StartingInstances"][0]
        return StateChange(inst.id, inst.label, s["PreviousState"]["Name"], s["CurrentState"]["Name"])

    def stop(self, ref: str) -> StateChange:
        inst = self.get_instance(ref)
        resp = self._call(self._ec2.stop_instances, InstanceIds=[inst.id])
        s = resp["StoppingInstances"][0]
        return StateChange(inst.id, inst.label, s["PreviousState"]["Name"], s["CurrentState"]["Name"])

    def reboot(self, ref: str) -> StateChange:
        inst = self.get_instance(ref)
        self._call(self._ec2.reboot_instances, InstanceIds=[inst.id])
        return StateChange(inst.id, inst.label, inst.state, inst.state)

    def wait_until(self, ref: str, state: str, timeout: int = 300) -> Instance:
        if state not in WAITERS:
            raise ValueError(f"Desteklenmeyen hedef durum: {state}")
        inst = self.get_instance(ref)
        delay = 5
        try:
            self._ec2.get_waiter(WAITERS[state]).wait(
                InstanceIds=[inst.id],
                WaiterConfig={"Delay": delay, "MaxAttempts": max(1, timeout // delay)},
            )
        except WaiterError as e:
            raise CloudError(f"`{inst.label}` {timeout} sn içinde '{state}' durumuna geçmedi.") from e
        return self.get_instance(inst.id)

    def cpu_utilization(self, instance_id: str, minutes: int = 15) -> Optional[float]:
        end = datetime.now(timezone.utc)
        try:
            resp = self._cw.get_metric_statistics(
                Namespace="AWS/EC2",
                MetricName="CPUUtilization",
                Dimensions=[{"Name": "InstanceId", "Value": instance_id}],
                StartTime=end - timedelta(minutes=minutes),
                EndTime=end,
                Period=300,
                Statistics=["Average"],
            )
        except (ClientError, BotoCoreError) as e:
            log.warning("CloudWatch metriği okunamadı: %s", e)
            return None
        points = sorted(resp.get("Datapoints", []), key=lambda d: d["Timestamp"])
        return round(points[-1]["Average"], 1) if points else None
