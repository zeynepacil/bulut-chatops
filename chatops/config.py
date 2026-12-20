"""Ortam değişkenlerinden ayar okuma. Kodda hiçbir gizli bilgi bulunmaz."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Settings:
    discord_token: str
    guild_id: Optional[int]
    audit_channel_id: Optional[int]
    aws_region: str
    managed_tag_key: str
    managed_tag_value: str
    rbac_file: str
    audit_file: Optional[str]


def _opt_int(value: Optional[str]) -> Optional[int]:
    value = (value or "").strip()
    return int(value) if value else None


def load_discord_token(region: str) -> str:
    """Önce DISCORD_TOKEN'a (yerel geliştirme), yoksa SSM Parameter Store'a bakar (bulut)."""
    token = os.getenv("DISCORD_TOKEN")
    if token:
        return token
    param = os.getenv("DISCORD_TOKEN_SSM_PARAM")
    if param:
        import boto3

        ssm = boto3.client("ssm", region_name=region)
        return ssm.get_parameter(Name=param, WithDecryption=True)["Parameter"]["Value"]
    raise RuntimeError("DISCORD_TOKEN ya da DISCORD_TOKEN_SSM_PARAM tanımlanmalı.")


def load_settings() -> Settings:
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "eu-central-1"
    return Settings(
        discord_token=load_discord_token(region),
        guild_id=_opt_int(os.getenv("DISCORD_GUILD_ID")),
        audit_channel_id=_opt_int(os.getenv("AUDIT_CHANNEL_ID")),
        aws_region=region,
        managed_tag_key=os.getenv("MANAGED_TAG_KEY", "ChatOps"),
        managed_tag_value=os.getenv("MANAGED_TAG_VALUE", "true"),
        rbac_file=os.getenv("RBAC_FILE", "config/rbac.yaml"),
        audit_file=os.getenv("AUDIT_FILE") or None,
    )
