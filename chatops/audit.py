"""Denetim kaydı (audit log).

Her komut denemesi (izin verilen ya da reddedilen) JSON satırı olarak:
  * stdout'a yazılır  -> bulutta Docker awslogs sürücüsü ile CloudWatch Logs'a gider
  * isteğe bağlı olarak bir dosyaya eklenir
  * bellekte son N kayıt tutulur (/audit komutu için)
  * kayıtlı dinleyicilere iletilir (ör. Discord denetim kanalı)
"""
from __future__ import annotations

import json
import logging
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Callable, Deque, Dict, List, Optional

from .rbac import Actor

log = logging.getLogger("chatops.audit")

OUTCOME_ICON = {
    "success": "✅",
    "noop": "ℹ️",
    "denied": "⛔",
    "not_managed": "🚫",
    "not_found": "❓",
    "invalid_state": "⚠️",
    "error": "❌",
}

AuditEvent = Dict[str, str]


class AuditLogger:
    def __init__(self, path: Optional[str] = None, maxlen: int = 500) -> None:
        self._path = path
        self._recent: Deque[AuditEvent] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._listeners: List[Callable[[AuditEvent], None]] = []

    def add_listener(self, callback: Callable[[AuditEvent], None]) -> None:
        self._listeners.append(callback)

    def record(self, actor: Actor, action: str, target: str, outcome: str, detail: str = "") -> AuditEvent:
        event: AuditEvent = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "user_id": actor.user_id,
            "user": actor.name,
            "action": action,
            "target": target,
            "outcome": outcome,
            "detail": detail,
        }
        line = json.dumps(event, ensure_ascii=False)
        log.info(line)
        with self._lock:
            self._recent.append(event)
            if self._path:
                with open(self._path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
        for callback in list(self._listeners):
            try:
                callback(event)
            except Exception:  # dinleyici hatası komutu bozmamalı
                log.exception("Audit dinleyicisi hata verdi")
        return event

    def recent(self, n: int = 10) -> List[AuditEvent]:
        with self._lock:
            return list(self._recent)[-n:]


def format_event(event: AuditEvent) -> str:
    ts = event["ts"][:19].replace("T", " ")
    icon = OUTCOME_ICON.get(event["outcome"], "•")
    text = f"`{ts}` {icon} **{event['user']}** → `{event['action']}` `{event['target']}` ({event['outcome']})"
    if event.get("detail"):
        text += f" — {event['detail']}"
    return text
