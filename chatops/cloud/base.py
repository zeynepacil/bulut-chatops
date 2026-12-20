"""Bulut sağlayıcıdan bağımsız soyutlama.

Bot yalnızca bu arayüzü bilir; AWS dışında bir sağlayıcı (ör. Azure) eklemek için
aynı metotları uygulayan yeni bir sınıf yazmak yeterlidir.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

try:
    from typing import Protocol
except ImportError:  # pragma: no cover
    from typing_extensions import Protocol  # type: ignore


class CloudError(Exception):
    """Sağlayıcı kaynaklı genel hata (mesajı kullanıcıya gösterilebilir)."""


class InstanceNotFound(CloudError):
    pass


class NotManagedError(CloudError):
    """Makine var ama bot tarafından yönetilmesine izin verilmemiş (etiket yok)."""


@dataclass(frozen=True)
class Instance:
    id: str
    name: str
    state: str
    instance_type: str
    public_ip: Optional[str] = None
    private_ip: Optional[str] = None
    launch_time: Optional[datetime] = None
    zone: Optional[str] = None

    @property
    def label(self) -> str:
        return self.name or self.id


@dataclass(frozen=True)
class StateChange:
    instance_id: str
    name: str
    previous: str
    current: str


class CloudProvider(Protocol):
    name: str

    def list_instances(self) -> List[Instance]: ...

    def get_instance(self, ref: str) -> Instance: ...

    def start(self, ref: str) -> StateChange: ...

    def stop(self, ref: str) -> StateChange: ...

    def reboot(self, ref: str) -> StateChange: ...

    def wait_until(self, ref: str, state: str, timeout: int = 300) -> Instance: ...

    def cpu_utilization(self, instance_id: str, minutes: int = 15) -> Optional[float]: ...
