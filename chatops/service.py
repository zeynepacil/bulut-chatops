"""ChatOps iş mantığı.

Sohbet platformundan (Slack) tamamen bağımsızdır: her metot bir `Actor` alır, önce yetki kontrolü
yapar, sonra bulut sağlayıcıyı çağırır ve sonucu denetim kaydına yazar.
Bu ayrım sayesinde tüm kurallar Slack olmadan birim testleriyle doğrulanır.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, List, Optional

from .audit import AuditLogger, format_event
from .cloud.base import CloudError, CloudProvider, Instance, InstanceNotFound, NotManagedError
from .rbac import RBAC, Actor, Perm

log = logging.getLogger(__name__)

STATE_ICON = {"running": "🟢", "stopped": "🔴", "pending": "🟡", "stopping": "🟡"}


@dataclass
class Result:
    ok: bool
    message: str
    code: str = "ok"  # ok | noop | denied | not_found | not_managed | invalid_state | error
    instance: Optional[Instance] = None
    instances: List[Instance] = field(default_factory=list)


def _icon(state: str) -> str:
    return STATE_ICON.get(state, "⚪")


def _uptime(launch_time: Optional[datetime]) -> Optional[str]:
    if not launch_time:
        return None
    seconds = int((datetime.now(timezone.utc) - launch_time).total_seconds())
    hours, rem = divmod(max(seconds, 0), 3600)
    return f"{hours} sa {rem // 60} dk"


class ChatOpsService:
    def __init__(
        self,
        provider: CloudProvider,
        rbac: RBAC,
        audit: AuditLogger,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.provider = provider
        self.rbac = rbac
        self.audit = audit
        self._clock = clock

    # ---- yetki ---------------------------------------------------------
    def authorize(self, actor: Actor, perm: str, action: str, target: str = "-") -> Optional[Result]:
        """İzin yoksa reddi kaydeder ve bir Result döndürür; izin varsa None."""
        if self.rbac.is_allowed(actor, perm):
            return None
        self.audit.record(actor, action, target, "denied", f"`{perm}` izni yok")
        return Result(False, f"⛔ Yetkiniz yok: bu işlem için `{perm}` izni gerekli.", code="denied")

    def _guarded(self, actor: Actor, perm: str, action: str, target: str, fn: Callable[[], Result]) -> Result:
        denied = self.authorize(actor, perm, action, target)
        if denied:
            return denied
        try:
            result = fn()
        except NotManagedError:
            result = Result(
                False,
                f"🚫 `{target}` bu bot tarafından yönetilmiyor (`ChatOps=true` etiketi yok).",
                code="not_managed",
            )
        except InstanceNotFound:
            result = Result(False, f"❓ `{target}` adında/ID'sinde bir makine bulunamadı.", code="not_found")
        except CloudError as e:
            result = Result(False, f"❌ {e}", code="error")
        except Exception as e:  # beklenmeyen hata: kullanıcıya genel mesaj, ayrıntı loga
            log.exception("%s sırasında beklenmeyen hata", action)
            result = Result(False, f"❌ Beklenmeyen hata: {type(e).__name__}", code="error")
        outcome = "success" if result.code == "ok" else result.code
        self.audit.record(actor, action, target, outcome, "" if result.ok else result.message)
        return result

    # ---- komutlar ------------------------------------------------------
    def whoami(self, actor: Actor) -> Result:
        roles = sorted(self.rbac.roles_of(actor)) or ["(rol yok)"]
        perms = sorted(self.rbac.permissions_of(actor)) or ["(izin yok)"]
        return Result(
            True,
            f"👤 **{actor.name}** (`{actor.user_id}`)\n"
            f"• Roller: {', '.join(roles)}\n"
            f"• İzinler: {', '.join(f'`{p}`' for p in perms)}",
        )

    def list_vms(self, actor: Actor) -> Result:
        def run() -> Result:
            instances = self.provider.list_instances()
            if not instances:
                return Result(True, "Yönetilen (`ChatOps=true`) makine bulunamadı.")
            lines = [f"**Yönetilen sanal makineler ({len(instances)})**"]
            for i in instances:
                ip = f" — {i.public_ip}" if i.public_ip else ""
                lines.append(f"{_icon(i.state)} `{i.label}` — `{i.id}` — {i.instance_type} — **{i.state}**{ip}")
            return Result(True, "\n".join(lines), instances=instances)

        return self._guarded(actor, Perm.VM_LIST, "vm.list", "*", run)

    def vm_status(self, actor: Actor, ref: str) -> Result:
        def run() -> Result:
            inst = self.provider.get_instance(ref)
            lines = [
                f"{_icon(inst.state)} **{inst.label}** (`{inst.id}`)",
                f"• Durum: **{inst.state}**",
                f"• Tip / bölge: {inst.instance_type} / {inst.zone or '?'}",
                f"• Genel IP: {inst.public_ip or '-'} | Özel IP: {inst.private_ip or '-'}",
            ]
            if inst.state == "running":
                uptime = _uptime(inst.launch_time)
                if uptime:
                    lines.append(f"• Çalışma süresi: {uptime}")
                cpu = self.provider.cpu_utilization(inst.id)
                lines.append(f"• CPU (son ölçüm, 5 dk ort.): {cpu}%" if cpu is not None else "• CPU: henüz veri yok")
            return Result(True, "\n".join(lines), instance=inst)

        return self._guarded(actor, Perm.VM_STATUS, "vm.status", ref, run)

    def start_vm(self, actor: Actor, ref: str) -> Result:
        def run() -> Result:
            inst = self.provider.get_instance(ref)
            if inst.state == "running":
                return Result(True, f"ℹ️ `{inst.label}` zaten çalışıyor.", code="noop", instance=inst)
            change = self.provider.start(inst.id)
            return Result(True, f"▶️ `{inst.label}` başlatılıyor ({change.previous} → {change.current}).", instance=inst)

        return self._guarded(actor, Perm.VM_START, "vm.start", ref, run)

    def stop_vm(self, actor: Actor, ref: str) -> Result:
        def run() -> Result:
            inst = self.provider.get_instance(ref)
            if inst.state == "stopped":
                return Result(True, f"ℹ️ `{inst.label}` zaten durdurulmuş.", code="noop", instance=inst)
            change = self.provider.stop(inst.id)
            return Result(True, f"⏹️ `{inst.label}` durduruluyor ({change.previous} → {change.current}).", instance=inst)

        return self._guarded(actor, Perm.VM_STOP, "vm.stop", ref, run)

    def reboot_vm(self, actor: Actor, ref: str) -> Result:
        def run() -> Result:
            inst = self.provider.get_instance(ref)
            if inst.state != "running":
                return Result(
                    False,
                    f"⚠️ `{inst.label}` şu an **{inst.state}**; yalnızca çalışan makine yeniden başlatılabilir.",
                    code="invalid_state",
                    instance=inst,
                )
            self.provider.reboot(inst.id)
            return Result(True, f"🔄 `{inst.label}` yeniden başlatılıyor.", instance=inst)

        return self._guarded(actor, Perm.VM_REBOOT, "vm.reboot", ref, run)

    def wait_for_state(self, actor: Actor, ref: str, state: str, timeout: int = 300) -> Result:
        """Başlat/durdur sonrası hedef duruma geçişi bekler ve süreyi ölçer (rapor için)."""

        def run() -> Result:
            started = self._clock()
            inst = self.provider.wait_until(ref, state, timeout)
            elapsed = self._clock() - started
            ip = f" Genel IP: {inst.public_ip}" if inst.public_ip else ""
            return Result(True, f"✅ `{inst.label}` artık **{inst.state}** ({elapsed:.1f} sn).{ip}", instance=inst)

        return self._guarded(actor, Perm.VM_STATUS, f"vm.wait.{state}", ref, run)

    def recent_audit(self, actor: Actor, n: int = 10) -> Result:
        denied = self.authorize(actor, Perm.AUDIT_READ, "audit.read")
        if denied:
            return denied
        events = self.audit.recent(n)
        if not events:
            return Result(True, "Henüz denetim kaydı yok.")
        return Result(True, "**Son denetim kayıtları**\n" + "\n".join(format_event(e) for e in events))
