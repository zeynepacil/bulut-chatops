import json

from chatops.config import Settings
from chatops.slack_bot import (
    CANCEL_ACTION,
    CONFIRM_ACTION,
    actor_from_action,
    actor_from_command,
    check_confirmation,
    confirm_blocks,
    create_app,
    parse_count,
    parse_vm,
    to_mrkdwn,
)


def test_to_mrkdwn_converts_bold():
    assert to_mrkdwn("**demo-web-1** `i-1`") == "*demo-web-1* `i-1`"


def test_parse_vm_takes_first_word():
    assert parse_vm("  demo-web-1 fazladan ") == "demo-web-1"
    assert parse_vm("") == ""
    assert parse_vm(None) == ""


def test_parse_count_is_clamped():
    assert parse_count("5") == 5
    assert parse_count("999") == 25
    assert parse_count("0") == 1
    assert parse_count("abc") == 10


def test_actor_from_slack_payloads():
    assert actor_from_command({"user_id": "U1", "user_name": "ali"}).user_id == "U1"
    assert actor_from_action({"user": {"id": "U2", "username": "ayse"}}).name == "ayse"


def test_confirm_buttons_carry_requester_and_vm():
    blocks = confirm_blocks("demo-web-1", "U1", now=1000)
    buttons = blocks[1]["elements"]
    assert [b["action_id"] for b in buttons] == [CONFIRM_ACTION, CANCEL_ACTION]
    assert json.loads(buttons[0]["value"]) == {"vm": "demo-web-1", "by": "U1", "ts": 1000}


def test_only_requester_can_confirm_and_it_expires():
    value = confirm_blocks("demo-web-1", "U1", now=1000)[1]["elements"][0]["value"]
    assert check_confirmation(value, "U1", now=1030) == ("ok", "demo-web-1")
    assert check_confirmation(value, "U9", now=1030) == ("not_owner", "demo-web-1")
    assert check_confirmation(value, "U1", now=1100) == ("expired", "demo-web-1")


def test_app_registers_all_commands(service):
    settings = Settings("xoxb-test", "xapp-test", None, "eu-central-1", "ChatOps", "true", "config/rbac.yaml", None)
    app = create_app(service, settings, token_verification_enabled=False)
    assert len(app._listeners) == 10  # 8 slash komutu + 2 buton
