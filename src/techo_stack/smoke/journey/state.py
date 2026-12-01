from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from techo_stack.smoke.outcome import CheckSkipped


@dataclass
class Journey:
    tag: str = field(default_factory=lambda: secrets.token_hex(4))
    sessions: Dict[str, object] = field(default_factory=dict)
    admin: Optional[object] = None
    totp_origin: str = ""
    mail_seen: Dict[str, set] = field(default_factory=dict)
    baseline: Dict[str, int] = field(default_factory=dict)
    rent: int = 0
    building: Optional[dict] = None
    unit: Optional[dict] = None
    lease: Optional[dict] = None
    current_invoice: Optional[dict] = None
    overdue_invoice: Optional[dict] = None
    payments: List[dict] = field(default_factory=list)
    schedule: Optional[object] = None
    reminder: Optional[dict] = None
    receipts: List[dict] = field(default_factory=list)
    chat_id: int = 0
    web_request: Optional[dict] = None
    web_attachment: str = ""
    bot_request: Optional[dict] = None


def journey(context) -> Journey:
    if getattr(context, "journey", None) is None:
        context.journey = Journey()
    return context.journey


def needs(context, *names: str):
    state = journey(context)
    missing = [name for name in names if not getattr(state, name)]
    if missing:
        raise CheckSkipped(f"depende de un paso anterior que no terminó ({', '.join(missing)})")
    return state
