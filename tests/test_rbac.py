import pytest

from chatops.rbac import RBAC, Actor, Perm
from tests.conftest import ADMIN, OPERATOR, RBAC_CONFIG, STRANGER, VIEWER


@pytest.fixture
def rbac():
    return RBAC.from_dict(RBAC_CONFIG)


def test_unknown_user_has_no_permissions(rbac):
    assert rbac.permissions_of(STRANGER) == set()
    for perm in Perm.ALL:
        assert not rbac.is_allowed(STRANGER, perm)


def test_viewer_can_read_but_not_change(rbac):
    assert rbac.is_allowed(VIEWER, Perm.VM_LIST)
    assert rbac.is_allowed(VIEWER, Perm.VM_STATUS)
    assert not rbac.is_allowed(VIEWER, Perm.VM_START)
    assert not rbac.is_allowed(VIEWER, Perm.VM_STOP)


def test_operator_can_start_stop_but_not_read_audit(rbac):
    assert rbac.is_allowed(OPERATOR, Perm.VM_START)
    assert rbac.is_allowed(OPERATOR, Perm.VM_STOP)
    assert not rbac.is_allowed(OPERATOR, Perm.AUDIT_READ)


def test_admin_wildcard_grants_everything(rbac):
    assert rbac.permissions_of(ADMIN) == set(Perm.ALL)


def test_role_is_bound_to_user_id_not_name(rbac):
    # Slack'te görünen ad değiştirilebilir; yetki yalnızca değişmeyen kullanıcı ID'sine bağlı
    assert rbac.permissions_of(Actor("999", "admin-user")) == set()


def test_user_id_may_be_int_in_config():
    rbac = RBAC.from_dict({"roles": {"admin": ["*"]}, "users": {123: "admin"}})
    assert rbac.is_allowed(Actor("123", "u"), Perm.VM_STOP)


def test_unknown_permission_in_config_is_rejected():
    with pytest.raises(ValueError):
        RBAC.from_dict({"roles": {"x": ["vm.destroy"]}})


def test_mapping_to_undefined_role_is_rejected():
    with pytest.raises(ValueError):
        RBAC.from_dict({"roles": {"viewer": ["vm.list"]}, "users": {"1": "superadmin"}})


def test_repo_rbac_file_is_valid():
    RBAC.from_file("config/rbac.yaml")
