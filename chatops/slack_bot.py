"""Slack arayüzü (Bolt + Socket Mode).

Socket Mode'da bot, Slack'e kendisi WebSocket bağlantısı açar; bu yüzden public URL
ya da açık gelen port gerekmez. Slash komutları ChatOpsService'e bağlanır.
Slack her komuta 3 sn içinde ack() bekler; uzun AWS işlemleri ack'ten sonra yapılır
ve sonuç response_url (respond) ile gönderilir.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Dict, List, Tuple

from slack_bolt import App

from .audit import AuditEvent, format_event
from .config import Settings
from .rbac import Actor, Perm
from .service import ChatOpsService, Result

log = logging.getLogger(__name__)

CONFIRM_TTL = 60  # sn; durdurma onayının geçerlilik süresi
CONFIRM_ACTION = "chatops_stop_confirm"
CANCEL_ACTION = "chatops_stop_cancel"

HELP_TEXT = """*ChatOps komutları*
`/chatops-whoami` — rolünüzü ve izinlerinizi gösterir
`/vm-list` — yönetilen makineleri listeler (`vm.list`)
`/vm-status <vm>` — durum, IP, çalışma süresi, CPU (`vm.status`)
`/vm-start <vm>` — makineyi başlatır (`vm.start`)
`/vm-stop <vm>` — onay sonrası makineyi durdurur (`vm.stop`)
`/vm-reboot <vm>` — makineyi yeniden başlatır (`vm.reboot`)
`/chatops-audit [adet]` — son denetim kayıtları (`audit.read`)
`<vm>`: makine adı (Name etiketi) veya instance ID. Yalnızca `ChatOps=true` etiketli makineler yönetilir."""


# ---- saf yardımcılar (birim testli) ------------------------------------
def to_mrkdwn(text: str) -> str:
    """Servis mesajlarındaki **kalın** biçimini Slack'in *kalın* biçimine çevirir."""
    return text.replace("**", "*")


def parse_vm(text: str | None) -> str:
    parts = (text or "").split()
    return parts[0] if parts else ""


def parse_count(text: str | None, default: int = 10, low: int = 1, high: int = 25) -> int:
    try:
        return max(low, min(high, int((text or "").strip())))
    except ValueError:
        return default


def actor_from_command(body: Dict[str, Any]) -> Actor:
    return Actor(user_id=body["user_id"], name=body.get("user_name") or body["user_id"])


def actor_from_action(body: Dict[str, Any]) -> Actor:
    user = body["user"]
    return Actor(user_id=user["id"], name=user.get("username") or user.get("name") or user["id"])


def confirm_blocks(vm: str, requester_id: str, now: float) -> List[Dict[str, Any]]:
    value = json.dumps({"vm": vm, "by": requester_id, "ts": int(now)})
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": f":warning: `{vm}` durdurulacak. Emin misiniz?"}},
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Evet, durdur"},
                    "style": "danger",
                    "action_id": CONFIRM_ACTION,
                    "value": value,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Vazgeç"},
                    "action_id": CANCEL_ACTION,
                    "value": value,
                },
            ],
        },
    ]


def check_confirmation(value: str, user_id: str, now: float, ttl: int = CONFIRM_TTL) -> Tuple[str, str]:
    """Onay butonunu doğrular. ("ok" | "not_owner" | "expired", vm) döndürür."""
    data = json.loads(value)
    if data["by"] != user_id:
        return "not_owner", data["vm"]
    if now - data["ts"] > ttl:
        return "expired", data["vm"]
    return "ok", data["vm"]


# ---- Slack uygulaması --------------------------------------------------
def create_app(service: ChatOpsService, settings: Settings, **app_kwargs: Any) -> App:
    app = App(token=settings.slack_bot_token, **app_kwargs)

    def send(respond: Callable, result: Result, public: bool = True) -> None:
        respond(text=to_mrkdwn(result.message), response_type="in_channel" if public else "ephemeral")

    def follow_state(respond: Callable, actor: Actor, vm: str, state: str) -> None:
        send(respond, service.wait_for_state(actor, vm, state))

    def need_vm(body: Dict[str, Any], respond: Callable) -> str:
        vm = parse_vm(body.get("text"))
        if not vm:
            respond(text=f"Kullanım: `{body['command']} <vm-adı veya instance-id>`", response_type="ephemeral")
        return vm

    @app.command("/chatops-help")
    def help_cmd(ack, respond):
        ack()
        respond(text=HELP_TEXT, response_type="ephemeral")

    @app.command("/chatops-whoami")
    def whoami(ack, body, respond):
        ack()
        send(respond, service.whoami(actor_from_command(body)), public=False)

    @app.command("/vm-list")
    def vm_list(ack, body, respond):
        ack()
        send(respond, service.list_vms(actor_from_command(body)))

    @app.command("/vm-status")
    def vm_status(ack, body, respond):
        ack()
        vm = need_vm(body, respond)
        if vm:
            send(respond, service.vm_status(actor_from_command(body), vm))

    @app.command("/vm-start")
    def vm_start(ack, body, respond):
        ack()
        vm = need_vm(body, respond)
        if not vm:
            return
        actor = actor_from_command(body)
        result = service.start_vm(actor, vm)
        send(respond, result)
        if result.ok and result.code == "ok":
            follow_state(respond, actor, vm, "running")

    @app.command("/vm-stop")
    def vm_stop(ack, body, respond):
        ack()
        vm = need_vm(body, respond)
        if not vm:
            return
        actor = actor_from_command(body)
        denied = service.authorize(actor, Perm.VM_STOP, "vm.stop", vm)
        if denied:
            send(respond, denied)
            return
        respond(
            text=f"`{vm}` durdurulacak. Emin misiniz?",
            blocks=confirm_blocks(vm, actor.user_id, time.time()),
            response_type="in_channel",
        )

    @app.action(CONFIRM_ACTION)
    def on_confirm(ack, body, respond):
        ack()
        actor = actor_from_action(body)
        status, vm = check_confirmation(body["actions"][0]["value"], actor.user_id, time.time())
        if status == "not_owner":
            respond(text="Bu onay size ait değil.", response_type="ephemeral", replace_original=False)
            return
        if status == "expired":
            respond(text="⌛ Onay süresi doldu, işlem iptal edildi.", replace_original=True)
            return
        respond(text=f"Onaylandı: `{vm}` için durdurma isteği gönderiliyor…", replace_original=True)
        result = service.stop_vm(actor, vm)
        respond(text=to_mrkdwn(result.message), response_type="in_channel", replace_original=False)
        if result.ok and result.code == "ok":
            respond(
                text=to_mrkdwn(service.wait_for_state(actor, vm, "stopped").message),
                response_type="in_channel",
                replace_original=False,
            )

    @app.action(CANCEL_ACTION)
    def on_cancel(ack, body, respond):
        ack()
        actor = actor_from_action(body)
        status, vm = check_confirmation(body["actions"][0]["value"], actor.user_id, time.time())
        if status == "not_owner":
            respond(text="Bu onay size ait değil.", response_type="ephemeral", replace_original=False)
            return
        respond(text=f"`{vm}` durdurma işlemi iptal edildi.", replace_original=True)

    @app.command("/vm-reboot")
    def vm_reboot(ack, body, respond):
        ack()
        vm = need_vm(body, respond)
        if vm:
            send(respond, service.reboot_vm(actor_from_command(body), vm))

    @app.command("/chatops-audit")
    def audit_cmd(ack, body, respond):
        ack()
        send(respond, service.recent_audit(actor_from_command(body), parse_count(body.get("text"))), public=False)

    if settings.audit_channel_id:

        def forward(event: AuditEvent) -> None:
            try:
                app.client.chat_postMessage(channel=settings.audit_channel_id, text=to_mrkdwn(format_event(event)))
            except Exception:
                log.exception("Denetim kanalına yazılamadı")

        service.audit.add_listener(forward)

    return app


def run(service: ChatOpsService, settings: Settings) -> None:
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    SocketModeHandler(create_app(service, settings), settings.slack_app_token).start()
