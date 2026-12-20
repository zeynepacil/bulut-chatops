"""Discord arayüzü: slash komutları ChatOpsService'e bağlar.

boto3 çağrıları bloklayıcı olduğu için asyncio.to_thread ile ayrı thread'de çalışır,
böylece bot bir AWS çağrısını beklerken diğer kullanıcılara yanıt vermeye devam eder.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import List, Optional, Set

import discord
from discord import app_commands

from .audit import AuditEvent, format_event
from .config import Settings
from .rbac import Actor, Perm
from .service import ChatOpsService, Result

log = logging.getLogger(__name__)

MAX_LEN = 1900
NAME_CACHE_TTL = 30  # sn; otomatik tamamlama her tuşta AWS'ye gitmesin

HELP_TEXT = """**ChatOps komutları**
`/whoami` — rolünüzü ve izinlerinizi gösterir
`/vm-list` — yönetilen makineleri listeler (`vm.list`)
`/vm-status <vm>` — durum, IP, çalışma süresi, CPU (`vm.status`)
`/vm-start <vm>` — makineyi başlatır (`vm.start`)
`/vm-stop <vm>` — onay sonrası makineyi durdurur (`vm.stop`)
`/vm-reboot <vm>` — makineyi yeniden başlatır (`vm.reboot`)
`/audit [adet]` — son denetim kayıtları (`audit.read`)
Yalnızca `ChatOps=true` etiketli makineler yönetilebilir."""


def actor_from(interaction: discord.Interaction) -> Actor:
    roles = getattr(interaction.user, "roles", None) or []
    role_names = tuple(r.name for r in roles if not r.is_default())
    return Actor(user_id=str(interaction.user.id), name=str(interaction.user), discord_roles=role_names)


def clip(text: str) -> str:
    return text if len(text) <= MAX_LEN else text[:MAX_LEN] + "\n…(kısaltıldı)"


class ConfirmView(discord.ui.View):
    """Yıkıcı işlemler için onay butonları; yalnızca komutu yazan kişi tıklayabilir."""

    def __init__(self, owner_id: int, timeout: float = 30) -> None:
        super().__init__(timeout=timeout)
        self.owner_id = owner_id
        self.value: Optional[bool] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Bu onay size ait değil.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Evet, durdur", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.value = True
        await interaction.response.edit_message(content="Onaylandı, işlem yapılıyor…", view=None)
        self.stop()

    @discord.ui.button(label="Vazgeç", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.value = False
        await interaction.response.edit_message(content="İşlem iptal edildi.", view=None)
        self.stop()


class ChatOpsBot(discord.Client):
    def __init__(self, service: ChatOpsService, settings: Settings) -> None:
        super().__init__(intents=discord.Intents.default())
        self.service = service
        self.settings = settings
        self.tree = app_commands.CommandTree(self)
        self._name_cache: tuple = (0.0, [])
        self._bg_tasks: Set[asyncio.Task] = set()
        register_commands(self)

    async def setup_hook(self) -> None:
        if self.settings.audit_channel_id:
            loop = asyncio.get_running_loop()

            def forward(event: AuditEvent) -> None:
                asyncio.run_coroutine_threadsafe(self._post_audit(event), loop)

            self.service.audit.add_listener(forward)

        if self.settings.guild_id:  # sunucuya özel senkron anında görünür
            guild = discord.Object(id=self.settings.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
        else:
            synced = await self.tree.sync()
        log.info("%d slash komutu senkronize edildi", len(synced))

    async def on_ready(self) -> None:
        log.info("Bot hazır: %s", self.user)

    async def _post_audit(self, event: AuditEvent) -> None:
        try:
            channel = self.get_channel(self.settings.audit_channel_id) or await self.fetch_channel(
                self.settings.audit_channel_id
            )
            await channel.send(clip(format_event(event)))
        except Exception:
            log.exception("Denetim kanalına yazılamadı")

    async def vm_names(self) -> List[str]:
        ts, names = self._name_cache
        if time.monotonic() - ts < NAME_CACHE_TTL:
            return names
        instances = await asyncio.to_thread(self.service.provider.list_instances)
        names = [i.label for i in instances]
        self._name_cache = (time.monotonic(), names)
        return names

    def spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)


def register_commands(bot: ChatOpsBot) -> None:
    tree = bot.tree
    service = bot.service

    async def run(interaction: discord.Interaction, fn, *args, ephemeral: bool = False) -> Result:
        await interaction.response.defer(thinking=True, ephemeral=ephemeral)
        result = await asyncio.to_thread(fn, actor_from(interaction), *args)
        await interaction.followup.send(clip(result.message), ephemeral=ephemeral)
        return result

    async def follow_state(interaction: discord.Interaction, vm: str, state: str) -> None:
        result = await asyncio.to_thread(service.wait_for_state, actor_from(interaction), vm, state)
        await interaction.followup.send(clip(result.message))

    async def vm_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        if not service.rbac.is_allowed(actor_from(interaction), Perm.VM_LIST):
            return []
        try:
            names = await bot.vm_names()
        except Exception:
            log.exception("Otomatik tamamlama başarısız")
            return []
        current = current.lower()
        return [app_commands.Choice(name=n, value=n) for n in names if current in n.lower()][:25]

    @tree.command(name="help", description="ChatOps komutlarını listeler")
    async def help_cmd(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(HELP_TEXT, ephemeral=True)

    @tree.command(name="whoami", description="Rolünüzü ve izinlerinizi gösterir")
    async def whoami(interaction: discord.Interaction) -> None:
        await run(interaction, service.whoami, ephemeral=True)

    @tree.command(name="vm-list", description="Yönetilen sanal makineleri listeler")
    async def vm_list(interaction: discord.Interaction) -> None:
        await run(interaction, service.list_vms)

    @tree.command(name="vm-status", description="Bir sanal makinenin durumunu gösterir")
    @app_commands.describe(vm="Makine adı (Name etiketi) veya instance ID")
    @app_commands.autocomplete(vm=vm_autocomplete)
    async def vm_status(interaction: discord.Interaction, vm: str) -> None:
        await run(interaction, service.vm_status, vm)

    @tree.command(name="vm-start", description="Bir sanal makineyi başlatır")
    @app_commands.describe(vm="Makine adı (Name etiketi) veya instance ID")
    @app_commands.autocomplete(vm=vm_autocomplete)
    async def vm_start(interaction: discord.Interaction, vm: str) -> None:
        result = await run(interaction, service.start_vm, vm)
        if result.ok and result.code == "ok":
            bot.spawn(follow_state(interaction, vm, "running"))

    @tree.command(name="vm-stop", description="Bir sanal makineyi (onay sonrası) durdurur")
    @app_commands.describe(vm="Makine adı (Name etiketi) veya instance ID")
    @app_commands.autocomplete(vm=vm_autocomplete)
    async def vm_stop(interaction: discord.Interaction, vm: str) -> None:
        actor = actor_from(interaction)
        denied = service.authorize(actor, Perm.VM_STOP, "vm.stop", vm)
        if denied:
            await interaction.response.send_message(denied.message)
            return
        view = ConfirmView(owner_id=interaction.user.id)
        await interaction.response.send_message(f"⚠️ `{vm}` durdurulacak. Emin misiniz?", view=view)
        await view.wait()
        if view.value is None:
            await interaction.edit_original_response(content="⌛ Onay süresi doldu, işlem iptal edildi.", view=None)
            return
        if not view.value:
            return
        result = await asyncio.to_thread(service.stop_vm, actor, vm)
        await interaction.followup.send(clip(result.message))
        if result.ok and result.code == "ok":
            bot.spawn(follow_state(interaction, vm, "stopped"))

    @tree.command(name="vm-reboot", description="Çalışan bir sanal makineyi yeniden başlatır")
    @app_commands.describe(vm="Makine adı (Name etiketi) veya instance ID")
    @app_commands.autocomplete(vm=vm_autocomplete)
    async def vm_reboot(interaction: discord.Interaction, vm: str) -> None:
        await run(interaction, service.reboot_vm, vm)

    @tree.command(name="audit", description="Son denetim kayıtlarını gösterir (yalnızca admin)")
    @app_commands.describe(adet="Gösterilecek kayıt sayısı (1-25)")
    async def audit(interaction: discord.Interaction, adet: app_commands.Range[int, 1, 25] = 10) -> None:
        await run(interaction, service.recent_audit, adet, ephemeral=True)

    @tree.error
    async def on_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        log.exception("Komut hatası", exc_info=error)
        msg = "❌ Komut işlenirken beklenmeyen bir hata oluştu."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
