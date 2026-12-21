"""Email adapter (blueprint 8).

Delivery is best-effort and never blocks the workflow: the durable record of a
chase is the ``messages`` row the Approval Gate's executor writes; actually
reaching an SMTP server (Mailpit in dev) is a side benefit. A failed send is
reported, not raised, so an approved action still completes.
"""

from __future__ import annotations

import asyncio
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol


@dataclass
class SendResult:
    delivered: bool
    to: str
    error: str | None = None


class EmailAdapter(Protocol):
    async def send(
        self, *, to: str, subject: str, body: str,
        sender: str = "accounts@cashcycle.local",
    ) -> SendResult: ...


class SmtpEmailAdapter:
    """Sends via SMTP (Mailpit in dev). Best-effort; failures are returned."""

    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port

    async def send(
        self, *, to: str, subject: str, body: str,
        sender: str = "accounts@cashcycle.local",
    ) -> SendResult:
        if not to:
            return SendResult(delivered=False, to=to, error="no recipient")
        try:
            await asyncio.to_thread(self._send_sync, to, subject, body, sender)
            return SendResult(delivered=True, to=to)
        except Exception as exc:  # delivery is best-effort
            return SendResult(delivered=False, to=to, error=str(exc))

    def _send_sync(self, to: str, subject: str, body: str, sender: str) -> None:
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(self.host, self.port, timeout=5) as smtp:
            smtp.send_message(msg)


@dataclass
class MemoryEmailAdapter:
    """Test double: records what would have been sent."""

    sent: list[dict] = field(default_factory=list)

    async def send(
        self, *, to: str, subject: str, body: str,
        sender: str = "accounts@cashcycle.local",
    ) -> SendResult:
        self.sent.append({"to": to, "subject": subject, "body": body})
        return SendResult(delivered=True, to=to)


__all__ = ["EmailAdapter", "MemoryEmailAdapter", "SendResult", "SmtpEmailAdapter"]
