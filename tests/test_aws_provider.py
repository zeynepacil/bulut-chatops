import pytest

from chatops.cloud.base import CloudError, InstanceNotFound, NotManagedError
from tests.conftest import launch, state_of


def test_list_returns_only_tagged_instances(provider, instances):
    names = [i.name for i in provider.list_instances()]
    assert names == ["demo-web-1", "demo-web-2"]
    assert "chatops-bot-host" not in names


def test_resolve_by_name_and_by_id(provider, instances):
    assert provider.get_instance("demo-web-1").id == instances["web1"]
    assert provider.get_instance(instances["web2"]).name == "demo-web-2"


def test_unknown_instance_raises_not_found(provider, instances):
    with pytest.raises(InstanceNotFound):
        provider.get_instance("yok-boyle-bir-makine")
    with pytest.raises(InstanceNotFound):
        provider.get_instance("i-0123456789abcdef0")


def test_untagged_instance_is_not_managed(provider, instances, ec2):
    with pytest.raises(NotManagedError):
        provider.stop("chatops-bot-host")
    assert state_of(ec2, instances["bot_host"]) == "running"


def test_stop_and_start_change_state(provider, instances, ec2):
    change = provider.stop("demo-web-1")
    assert change.previous == "running"
    stopped = provider.wait_until("demo-web-1", "stopped", timeout=30)
    assert stopped.state == "stopped"

    provider.start("demo-web-1")
    assert provider.wait_until("demo-web-1", "running", timeout=30).state == "running"


def test_duplicate_names_are_ambiguous(provider, ec2):
    launch(ec2, "ayni-isim")
    launch(ec2, "ayni-isim")
    with pytest.raises(CloudError):
        provider.get_instance("ayni-isim")


def test_cpu_utilization_without_data_returns_none(provider, instances):
    assert provider.cpu_utilization(instances["web1"]) is None
