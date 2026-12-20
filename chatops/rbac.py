"""Rol tabanlı yetkilendirme (RBAC).

Slack kullanıcı ID'si (ör. U012ABCDEF) config/rbac.yaml içinde bir role eşlenir.
Eşleşmesi olmayan kullanıcının hiçbir izni yoktur (varsayılan: reddet).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Mapping, Set

import yaml


class Perm:
    VM_LIST = "vm.list"
    VM_STATUS = "vm.status"
    VM_START = "vm.start"
    VM_STOP = "vm.stop"
    VM_REBOOT = "vm.reboot"
    AUDIT_READ = "audit.read"

    ALL = frozenset({VM_LIST, VM_STATUS, VM_START, VM_STOP, VM_REBOOT, AUDIT_READ})


WILDCARD = "*"


@dataclass(frozen=True)
class Actor:
    """Komutu çalıştıran kişi (sohbet platformundan bağımsız temsil)."""

    user_id: str
    name: str


class RBAC:
    def __init__(self, roles: Mapping[str, Iterable[str]], users: Mapping[str, str] | None = None) -> None:
        self._roles: Dict[str, Set[str]] = {name: set(perms or []) for name, perms in roles.items()}
        self._users: Dict[str, str] = {str(k): v for k, v in (users or {}).items()}
        self._validate()

    # ---- yükleme -------------------------------------------------------
    @classmethod
    def from_dict(cls, data: Mapping) -> RBAC:
        return cls(roles=data.get("roles") or {}, users=data.get("users") or {})

    @classmethod
    def from_file(cls, path: str) -> RBAC:
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(yaml.safe_load(f) or {})

    def _validate(self) -> None:
        for role, perms in self._roles.items():
            unknown = {p for p in perms if p != WILDCARD and p not in Perm.ALL}
            if unknown:
                raise ValueError(f"'{role}' rolünde bilinmeyen izin(ler): {sorted(unknown)}")
        for user, role in self._users.items():
            if role not in self._roles:
                raise ValueError(f"users.{user} tanımsız role işaret ediyor: '{role}'")

    # ---- sorgular ------------------------------------------------------
    def roles_of(self, actor: Actor) -> Set[str]:
        role = self._users.get(str(actor.user_id))
        return {role} if role else set()

    def permissions_of(self, actor: Actor) -> Set[str]:
        perms: Set[str] = set()
        for role in self.roles_of(actor):
            role_perms = self._roles.get(role, set())
            perms |= set(Perm.ALL) if WILDCARD in role_perms else role_perms
        return perms

    def is_allowed(self, actor: Actor, permission: str) -> bool:
        return permission in self.permissions_of(actor)
