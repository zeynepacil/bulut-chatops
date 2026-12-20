from __future__ import annotations

import boto3
import pytest
from moto import mock_aws

from chatops.audit import AuditLogger
from chatops.cloud.aws_ec2 import AwsEc2Provider
from chatops.rbac import RBAC, Actor
from chatops.service import ChatOpsService

REGION = "eu-central-1"

RBAC_CONFIG = {
    "roles": {
        "viewer": ["vm.list", "vm.status"],
        "operator": ["vm.list", "vm.status", "vm.start", "vm.stop", "vm.reboot"],
        "admin": ["*"],
    },
    "users": {"1": "admin", "2": "operator", "3": "viewer"},
    "discord_roles": {"Cloud-Operator": "operator", "Cloud-Viewer": "viewer"},
}


@pytest.fixture(autouse=True)
def fake_aws_credentials(monkeypatch):
    # Testler asla gerçek AWS hesabına dokunmasın
    for key, value in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": REGION,
    }.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def ec2():
    with mock_aws():
        yield boto3.client("ec2", region_name=REGION)


def launch(ec2, name: str, managed: bool = True) -> str:
    tags = [{"Key": "Name", "Value": name}]
    if managed:
        tags.append({"Key": "ChatOps", "Value": "true"})
    image_id = ec2.describe_images(Owners=["amazon"])["Images"][0]["ImageId"]
    resp = ec2.run_instances(
        ImageId=image_id,
        MinCount=1,
        MaxCount=1,
        InstanceType="t3.micro",
        TagSpecifications=[{"ResourceType": "instance", "Tags": tags}],
    )
    return resp["Instances"][0]["InstanceId"]


def state_of(ec2, instance_id: str) -> str:
    return ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]["State"]["Name"]


@pytest.fixture
def instances(ec2):
    return {
        "web1": launch(ec2, "demo-web-1"),
        "web2": launch(ec2, "demo-web-2"),
        "bot_host": launch(ec2, "chatops-bot-host", managed=False),
    }


@pytest.fixture
def provider(ec2):
    return AwsEc2Provider(REGION, ec2_client=ec2, cloudwatch_client=boto3.client("cloudwatch", region_name=REGION))


@pytest.fixture
def rbac():
    return RBAC.from_dict(RBAC_CONFIG)


@pytest.fixture
def audit():
    return AuditLogger()


@pytest.fixture
def service(provider, rbac, audit):
    return ChatOpsService(provider, rbac, audit)


ADMIN = Actor("1", "admin-user")
OPERATOR = Actor("2", "operator-user")
VIEWER = Actor("3", "viewer-user")
STRANGER = Actor("999", "yabanci")
ROLE_OPERATOR = Actor("50", "rol-ile-operator", discord_roles=("Cloud-Operator",))
