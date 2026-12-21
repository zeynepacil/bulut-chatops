"""CloudFormation şablonunun yapısal kontrolleri (AWS'ye bağlanmadan)."""
import yaml


class _CfnLoader(yaml.SafeLoader):
    pass


# !Ref, !Sub, !GetAtt gibi CloudFormation etiketlerini sade değer olarak oku
_CfnLoader.add_multi_constructor("!", lambda loader, suffix, node: loader.construct_scalar(node)
                                 if isinstance(node, yaml.ScalarNode) else None)


def load_template():
    with open("infra/cloudformation.yaml", encoding="utf-8") as f:
        return yaml.load(f, Loader=_CfnLoader)


def test_token_parameters_point_to_ssm_paths():
    params = load_template()["Parameters"]
    for name in ("SlackBotTokenParam", "SlackAppTokenParam"):
        assert str(params[name]["Default"]).startswith("/chatops/"), name


def test_bot_host_is_not_managed_by_bot():
    tags = {t["Key"]: t["Value"] for t in load_template()["Resources"]["BotInstance"]["Properties"]["Tags"]}
    assert "ChatOps" not in tags


def test_demo_vms_are_tagged_for_chatops():
    resources = load_template()["Resources"]
    for vm in ("DemoVm1", "DemoVm2"):
        tags = {t["Key"]: t["Value"] for t in resources[vm]["Properties"]["Tags"]}
        assert tags.get("ChatOps") == "true"


def test_bot_security_group_has_no_inbound_rules():
    sg = load_template()["Resources"]["BotSecurityGroup"]["Properties"]
    assert "SecurityGroupIngress" not in sg
