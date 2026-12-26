"""The SMTP provider reports what the server did with the message, whatever
happens to the connection afterwards (#1787)."""

from __future__ import annotations

import smtplib

import pytest

from app.core.email.providers.base import EmailMessage, EmailStatus
from app.core.email.providers.smtp import SMTPProvider


class _FakeServer:
    """Stands in for ``smtplib.SMTP``; the hooks say what raises."""

    send_error: Exception | None = None
    quit_error: Exception | None = None
    accepted: int = 0

    def __init__(self, *args, **kwargs) -> None:
        pass

    def sendmail(self, *args) -> None:
        if type(self).send_error:
            raise type(self).send_error
        type(self).accepted += 1

    def quit(self) -> None:
        if type(self).quit_error:
            raise type(self).quit_error


def _send(monkeypatch, *, send_error=None, quit_error=None):
    server = type("Server", (_FakeServer,), {"send_error": send_error, "quit_error": quit_error})
    monkeypatch.setattr(smtplib, "SMTP", server)
    provider = SMTPProvider(host="smtp.example.com", port=25, use_tls=False)
    result = provider._send_sync(
        EmailMessage(to_email="patient@example.com", subject="Hola", body_html="<p>Hola</p>")
    )
    return server, result


@pytest.mark.parametrize(
    "quit_error",
    [smtplib.SMTPServerDisconnected("Connection unexpectedly closed"), ConnectionResetError()],
)
def test_accepted_message_is_success_when_quit_fails(monkeypatch, quit_error) -> None:
    server, result = _send(monkeypatch, quit_error=quit_error)

    assert server.accepted == 1
    assert result.status == EmailStatus.SUCCESS


def test_failed_quit_does_not_hide_the_send_error(monkeypatch) -> None:
    _, result = _send(
        monkeypatch,
        send_error=smtplib.SMTPRecipientsRefused({"patient@example.com": (550, b"unknown")}),
        quit_error=smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
    )

    assert result.status == EmailStatus.FAILED
    assert result.error_message.startswith("Recipients refused")
