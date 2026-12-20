"""Uçtan uca komut senaryoları (AWS moto ile taklit edilir).

Projenin beklenen çıktısı: "yetkisiz kullanıcının engellendiği test" -> test_unauthorized_*
"""
from tests.conftest import ADMIN, OPERATOR, ROLE_OPERATOR, STRANGER, VIEWER, state_of


# ---- Yetkisiz kullanıcı engelleme ---------------------------------------
def test_unauthorized_user_cannot_stop_vm(service, instances, ec2, audit):
    result = service.stop_vm(STRANGER, "demo-web-1")

    assert not result.ok
    assert result.code == "denied"
    assert state_of(ec2, instances["web1"]) == "running"  # makineye dokunulmadı
    last = audit.recent(1)[0]
    assert (last["user_id"], last["action"], last["outcome"]) == ("999", "vm.stop", "denied")


def test_unauthorized_user_cannot_even_list(service, instances):
    result = service.list_vms(STRANGER)
    assert result.code == "denied"
    assert "demo-web-1" not in result.message


def test_viewer_cannot_start_or_stop(service, instances, ec2):
    service.provider.stop("demo-web-2")
    service.provider.wait_until("demo-web-2", "stopped", timeout=30)

    assert service.start_vm(VIEWER, "demo-web-2").code == "denied"
    assert state_of(ec2, instances["web2"]) == "stopped"

    assert service.stop_vm(VIEWER, "demo-web-1").code == "denied"
    assert state_of(ec2, instances["web1"]) == "running"


def test_operator_cannot_read_audit(service):
    assert service.recent_audit(OPERATOR).code == "denied"


# ---- Yetkili kullanıcı işlemleri ----------------------------------------
def test_operator_can_stop_and_start(service, instances, ec2):
    stop = service.stop_vm(OPERATOR, "demo-web-1")
    assert stop.ok and stop.code == "ok"
    assert state_of(ec2, instances["web1"]) in ("stopping", "stopped")

    waited = service.wait_for_state(OPERATOR, "demo-web-1", "stopped", timeout=30)
    assert waited.ok and "stopped" in waited.message

    start = service.start_vm(OPERATOR, "demo-web-1")
    assert start.ok
    assert service.wait_for_state(OPERATOR, "demo-web-1", "running", timeout=30).ok


def test_discord_role_based_operator_can_stop(service, instances, ec2):
    assert service.stop_vm(ROLE_OPERATOR, "demo-web-2").ok
    assert state_of(ec2, instances["web2"]) in ("stopping", "stopped")


def test_start_on_running_vm_is_noop(service, instances):
    result = service.start_vm(OPERATOR, "demo-web-1")
    assert result.ok and result.code == "noop"


def test_reboot_requires_running_state(service, instances):
    assert service.reboot_vm(OPERATOR, "demo-web-1").ok
    service.provider.stop("demo-web-1")
    service.provider.wait_until("demo-web-1", "stopped", timeout=30)
    assert service.reboot_vm(OPERATOR, "demo-web-1").code == "invalid_state"


def test_viewer_can_list_and_see_status(service, instances):
    listing = service.list_vms(VIEWER)
    assert listing.ok and len(listing.instances) == 2
    status = service.vm_status(VIEWER, "demo-web-1")
    assert status.ok and "running" in status.message


# ---- Etiket koruması ve hata durumları -----------------------------------
def test_admin_cannot_touch_untagged_instance(service, instances, ec2):
    result = service.stop_vm(ADMIN, "chatops-bot-host")
    assert result.code == "not_managed"
    assert state_of(ec2, instances["bot_host"]) == "running"


def test_missing_vm_reports_not_found(service, instances):
    assert service.vm_status(ADMIN, "olmayan-vm").code == "not_found"


# ---- Denetim kaydı -------------------------------------------------------
def test_every_attempt_is_audited(service, instances, audit):
    service.stop_vm(STRANGER, "demo-web-1")
    service.stop_vm(OPERATOR, "demo-web-1")
    service.stop_vm(ADMIN, "chatops-bot-host")

    outcomes = [(e["user"], e["outcome"]) for e in audit.recent(10)]
    assert outcomes == [("yabanci", "denied"), ("operator-user", "success"), ("admin-user", "not_managed")]

    report = service.recent_audit(ADMIN, 10)
    assert report.ok and "yabanci" in report.message


def test_whoami_lists_permissions(service):
    assert "vm.start" in service.whoami(OPERATOR).message
    assert "(rol yok)" in service.whoami(STRANGER).message
