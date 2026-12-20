"""Ortam değişkenlerinden ayar okuma. Kodda hiçbir gizli bilgi bulunmaz.

Tokenler yerelde ortam değişkeninden (SLACK_BOT_TOKEN), bulutta ise SSM Parameter
Store'dan (SLACK_BOT_TOKEN_SSM_PARAM) okunur.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Settings:
    slack_bot_token: str
    slack_app_token: str
    audit_channel_id: Optional[str]
    aws_region: str
    managed_tag_key: str
    managed_tag_value: str
    rbac_file: str
    audit_file: Optional[str]


def load_secret(name: str, region: str) -> str:
    value = os.getenv(name)
    if value:
        return value
    param = os.getenv(f"{name}_SSM_PARAM")
    if param:
        import boto3

        ssm = boto3.client("ssm", region_name=region)
        return ssm.get_parameter(Name=param, WithDecryption=True)["Parameter"]["Value"]
    raise RuntimeError(f"{name} ya da {name}_SSM_PARAM tanımlanmalı.")


def load_settings() -> Settings:
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "eu-central-1"
    return Settings(
        slack_bot_token=load_secret("SLACK_BOT_TOKEN", region),
        slack_app_token=load_secret("SLACK_APP_TOKEN", region),
        audit_channel_id=os.getenv("AUDIT_CHANNEL_ID") or None,
        aws_region=region,
        managed_tag_key=os.getenv("MANAGED_TAG_KEY", "ChatOps"),
        managed_tag_value=os.getenv("MANAGED_TAG_VALUE", "true"),
        rbac_file=os.getenv("RBAC_FILE", "config/rbac.yaml"),
        audit_file=os.getenv("AUDIT_FILE") or None,
    )
