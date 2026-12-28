"""Tests for outbound messages log, summary, retry/cancel, consent status, and skip details."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.permissions import has_permission
from app.core.auth.service import create_access_token
from app.core.utils.dates import clinic_today_for, clinic_zone_for
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.models import CommunicationMessage, NotificationPreference
from app.modules.notifications.service import NotificationService
from app.modules.patients.models import Patient

pytestmark = pytest.mark.asyncio

BASE = "/api/v1/notifications"


async def _create_staff_headers(db, clinic_id, role: str) -> tuple[User, dict[str, str]]:
    user = User(
        email=f"{role}-{uuid4().hex[:8]}@example.test",
        password_hash="not-a-real-hash",
        first_name=role.capitalize(),
        last_name="Synthetic",
    )
    db.add(user)
    await db.flush()
    db.add(ClinicMembership(user_id=user.id, clinic_id=clinic_id, role=role))
    await db.commit()
    token = create_access_token(user.id, token_version=user.token_version)
    return user, {"Authorization": f"Bearer {token}"}


async def _create_patient(db, clinic_id, **overrides) -> Patient:
    values = {
        "clinic_id": clinic_id,
        "first_name": "Alex",
        "last_name": "Synthetic",
        "email": f"alex-{uuid4().hex[:6]}@example.test",
        "phone": "+34600000111",
    }
    values.update(overrides)
    patient = Patient(**values)
    db.add(patient)
    await db.commit()
    await db.refresh(patient)
    return patient


async def _create_msg(db, clinic_id, patient_id=None, **overrides) -> CommunicationMessage:
    values = {
        "clinic_id": clinic_id,
        "patient_id": patient_id,
        "channel": "email",
        "direction": "outbound",
        "to_address": "alex@example.test",
        "template_key": "appointment_confirmation",
        "message_kind": "template",
        "status": "sent",
        "attempts": 1,
        "max_attempts": 5,
        "context_data": {"locale": "es", "patient_name": "Alex Synthetic", "clinic_name": "Demo"},
    }
    values.update(overrides)
    msg = CommunicationMessage(**values)
    db.add(msg)
    await db.commit()
    await db.refresh(msg)
    return msg


async def test_logs_manage_permission_is_admin_only():
    assert has_permission("admin", "notifications.logs.manage") is True
    for role in ("dentist", "hygienist", "assistant", "receptionist"):
        assert has_permission(role, "notifications.logs.manage") is False


async def test_logs_filters_patient_name_and_tenant_isolation(
    client: AsyncClient, auth_headers, db_session, test_clinic
):
    p1 = await _create_patient(db_session, test_clinic.id, first_name="Lucía", last_name="Muñoz")
    p2 = await _create_patient(db_session, test_clinic.id, first_name="Carlos", last_name="Prueba")
    other_clinic = Clinic(id=uuid4(), name="Other Clinic", tax_id="B99999999", settings={})
    db_session.add(other_clinic)
    await db_session.commit()
    p_other = await _create_patient(
        db_session, other_clinic.id, first_name="Hidden", last_name="Other"
    )

    now = datetime.now(UTC)
    old = now - timedelta(days=10)

    m_email = await _create_msg(
        db_session,
        test_clinic.id,
        p1.id,
        channel="email",
        status="failed",
        attempts=5,
        max_attempts=5,
        template_key="appointment_reminder",
        to_address="lucia@example.test",
        error_message="SMTP 550",
        created_at=now,
    )
    m_retrying_failed = await _create_msg(
        db_session,
        test_clinic.id,
        p2.id,
        channel="sms",
        status="failed",
        attempts=1,
        max_attempts=5,
        template_key="appointment_reminder",
        to_address="+34600000222",
        error_message="temporary 503",
        created_at=old,
    )
    m_wa_pending = await _create_msg(
        db_session,
        test_clinic.id,
        p2.id,
        channel="whatsapp",
        status="awaiting_manual",
        template_key="budget_sent",
        to_address="+34600000222",
        created_at=old,
    )
    m_inbound = await _create_msg(
        db_session,
        test_clinic.id,
        p1.id,
        channel="whatsapp",
        direction="inbound",
        status="received",
        template_key="inbound",
        to_address="+34600000111",
        created_at=now,
    )
    m_skipped_consent = await _create_msg(
        db_session,
        test_clinic.id,
        p2.id,
        channel="email",
        status="skipped",
        error_message="no_viable_channel",
        context_data={"skip_detail": "patient_opted_out_email"},
        created_at=now,
    )
    await _create_msg(
        db_session,
        other_clinic.id,
        p_other.id,
        channel="email",
        status="failed",
        to_address="hidden@example.test",
        created_at=now,
    )

    # Default direction=outbound excludes inbound and other clinic
    res = await client.get(f"{BASE}/logs", headers=auth_headers)
    assert res.status_code == 200, res.text
    ids = {row["id"] for row in res.json()["data"]}
    assert str(m_email.id) in ids
    assert str(m_wa_pending.id) in ids
    assert str(m_skipped_consent.id) in ids
    assert str(m_inbound.id) not in ids
    assert all(row["clinic_id"] == str(test_clinic.id) for row in res.json()["data"])

    # Patient full name is returned
    by_id = {row["id"]: row for row in res.json()["data"]}
    assert by_id[str(m_email.id)]["patient_name"] == "Lucía Muñoz"
    assert by_id[str(m_skipped_consent.id)]["status_reason"] == "patient_opted_out_email"
    assert by_id[str(m_skipped_consent.id)]["skip_category"] == "consent"

    # direction=all includes inbound
    res_all = await client.get(
        f"{BASE}/logs", params={"patient_id": str(p1.id), "direction": "all"}, headers=auth_headers
    )
    assert {row["id"] for row in res_all.json()["data"]} == {str(m_email.id), str(m_inbound.id)}

    # channel filter
    res_wa = await client.get(f"{BASE}/logs", params={"channel": "whatsapp"}, headers=auth_headers)
    assert [row["id"] for row in res_wa.json()["data"]] == [str(m_wa_pending.id)]

    # status=pending shortcut includes queued/sending/awaiting_manual AND retrying failed rows
    res_pending = await client.get(
        f"{BASE}/logs", params={"status": "pending"}, headers=auth_headers
    )
    assert {row["id"] for row in res_pending.json()["data"]} == {
        str(m_wa_pending.id),
        str(m_retrying_failed.id),
    }

    # skip_category=consent filter
    res_consent = await client.get(
        f"{BASE}/logs", params={"skip_category": "consent"}, headers=auth_headers
    )
    assert [row["id"] for row in res_consent.json()["data"]] == [str(m_skipped_consent.id)]

    # date_from filter excludes 10-day-old row
    cutoff = (now - timedelta(days=2)).date().isoformat()
    res_recent = await client.get(
        f"{BASE}/logs", params={"date_from": cutoff}, headers=auth_headers
    )
    recent_ids = {row["id"] for row in res_recent.json()["data"]}
    assert str(m_email.id) in recent_ids
    assert str(m_wa_pending.id) not in recent_ids

    # patient_search matches patient name
    res_search = await client.get(
        f"{BASE}/logs", params={"patient_search": "lucia munoz"}, headers=auth_headers
    )
    assert [row["id"] for row in res_search.json()["data"]] == [str(m_email.id)]


async def test_summary_and_failed_count_respect_windows_and_tenant(
    client: AsyncClient, auth_headers, db_session, test_clinic
):
    other_clinic = Clinic(id=uuid4(), name="Other Clinic", tax_id="B88888888", settings={})
    db_session.add(other_clinic)
    await db_session.commit()

    now = datetime.now(UTC)
    await _create_msg(
        db_session, test_clinic.id, status="failed", attempts=5, max_attempts=5, created_at=now
    )
    await _create_msg(
        db_session,
        test_clinic.id,
        status="failed",
        attempts=1,
        max_attempts=5,
        created_at=now - timedelta(days=12),
    )
    await _create_msg(
        db_session, test_clinic.id, status="queued", created_at=now - timedelta(days=40)
    )
    await _create_msg(db_session, test_clinic.id, status="awaiting_manual", created_at=now)
    await _create_msg(
        db_session,
        test_clinic.id,
        status="skipped",
        error_message="do_not_contact",
        created_at=now,
    )
    # Other clinic noise must never appear
    await _create_msg(db_session, other_clinic.id, status="failed", created_at=now)

    res = await client.get(f"{BASE}/logs/summary", headers=auth_headers)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["failed"] == 2
    assert data["failed_last_7_days"] == 1
    assert data["pending"] == 3  # queued (even >30d) + awaiting_manual + retrying failed (< max)
    assert data["skipped_consent"] == 1

    count_res = await client.get(f"{BASE}/logs/failed-count", headers=auth_headers)
    assert count_res.status_code == 200
    assert count_res.json()["data"] == 1


async def test_summary_window_matches_list_from_since(
    client: AsyncClient, auth_headers, db_session, test_clinic
):
    """#1946: a 30-day counter click lists ``date_from=since``; both see the same rows."""
    test_clinic.timezone = "Europe/Madrid"
    await db_session.commit()
    zone = await clinic_zone_for(db_session, test_clinic.id)
    since = await clinic_today_for(db_session, test_clinic.id) - timedelta(days=30)
    # Just after the clinic's midnight on the window's first day: before the
    # old rolling ``now - 30 days`` bound, inside the clinic-day window.
    edge = datetime(since.year, since.month, since.day, 0, 1, tzinfo=zone).astimezone(UTC)
    now = datetime.now(UTC)
    for created_at in (now - timedelta(days=2), edge, edge - timedelta(minutes=2)):
        await _create_msg(
            db_session,
            test_clinic.id,
            status="failed",
            attempts=5,
            max_attempts=5,
            created_at=created_at,
        )
    for created_at in (now - timedelta(days=3), edge, now - timedelta(days=60)):
        await _create_msg(
            db_session,
            test_clinic.id,
            status="skipped",
            error_message="patient_opted_out",
            created_at=created_at,
        )

    summary = (await client.get(f"{BASE}/logs/summary", headers=auth_headers)).json()["data"]
    assert summary["since"] == since.isoformat()

    failed = (
        await client.get(
            f"{BASE}/logs",
            params={"status": "failed", "date_from": summary["since"]},
            headers=auth_headers,
        )
    ).json()
    consent = (
        await client.get(
            f"{BASE}/logs",
            params={
                "status": "skipped",
                "skip_category": "consent",
                "date_from": summary["since"],
            },
            headers=auth_headers,
        )
    ).json()
    assert (summary["failed"], failed["total"]) == (2, 2)
    assert (summary["skipped_consent"], consent["total"]) == (2, 2)


async def test_logs_date_to_includes_the_whole_clinic_day(
    client: AsyncClient, auth_headers, db_session, test_clinic
):
    """#1946: ``date_to=<today>`` is a clinic day, not "up to UTC midnight"."""
    msg = await _create_msg(db_session, test_clinic.id, created_at=datetime.now(UTC))
    today = (await clinic_today_for(db_session, test_clinic.id)).isoformat()
    res = await client.get(
        f"{BASE}/logs", params={"date_from": today, "date_to": today}, headers=auth_headers
    )
    assert [row["id"] for row in res.json()["data"]] == [str(msg.id)]


async def test_retry_failed_resets_attempts_preserves_dedup_and_audits(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg = await _create_msg(
        db_session,
        test_clinic.id,
        test_patient.id,
        status="failed",
        attempts=5,
        max_attempts=5,
        error_message="SMTP timeout",
        dedup_key="appointment_reminder:synth-1",
    )

    clinic_id = test_clinic.id
    msg_id = msg.id
    res = await client.post(f"{BASE}/messages/{msg_id}/retry", headers=auth_headers)
    assert res.status_code == 200, res.text
    body = res.json()["data"]
    assert body["status"] == "queued"
    assert body["attempts"] == 0
    assert body["max_attempts"] == 5
    assert body["error_message"] is None
    assert body["next_attempt_at"] is not None
    assert body["triggered_by_user_id"] is not None

    # Same row updated in place, dedup_key intact, audit recorded in context_data
    db_session.expire_all()
    rows = (
        (
            await db_session.execute(
                select(CommunicationMessage).where(
                    CommunicationMessage.clinic_id == clinic_id,
                    CommunicationMessage.dedup_key == "appointment_reminder:synth-1",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].id == msg_id
    actions = rows[0].context_data.get("_manual_actions", [])
    assert len(actions) == 1
    assert actions[0]["action"] == "retry"
    assert actions[0]["previous_attempts"] == 5

    # Retrying an already-queued message returns 409
    again = await client.post(f"{BASE}/messages/{msg_id}/retry", headers=auth_headers)
    assert again.status_code == 409


async def test_retry_respects_revoked_consent_and_marks_skipped(
    client: AsyncClient, auth_headers, db_session, test_clinic
):
    patient = await _create_patient(db_session, test_clinic.id, do_not_contact=True)
    msg = await _create_msg(
        db_session,
        test_clinic.id,
        patient.id,
        channel="email",
        status="failed",
        attempts=3,
        error_message="SMTP error",
    )

    res = await client.post(f"{BASE}/messages/{msg.id}/retry", headers=auth_headers)
    assert res.status_code == 200, res.text
    body = res.json()["data"]
    assert body["status"] == "skipped"
    assert body["status_reason"] == "do_not_contact"
    assert body["skip_category"] == "consent"
    assert body["next_attempt_at"] is None


async def test_retry_respects_channel_opt_out_and_verified_consents(
    client: AsyncClient, auth_headers, db_session, test_clinic
):
    patient = await _create_patient(db_session, test_clinic.id)
    prefs = NotificationPreference(
        clinic_id=test_clinic.id,
        patient_id=patient.id,
        email_enabled=False,
    )
    db_session.add(prefs)
    await db_session.commit()

    msg = await _create_msg(
        db_session,
        test_clinic.id,
        patient.id,
        channel="email",
        status="failed",
        attempts=2,
        error_message="SMTP error",
    )

    res = await client.post(f"{BASE}/messages/{msg.id}/retry", headers=auth_headers)
    assert res.status_code == 200
    assert res.json()["data"]["status"] == "skipped"
    assert res.json()["data"]["status_reason"] == "patient_opted_out_email"


async def test_cancel_pending_message_marks_skipped_with_stable_code(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg_q = await _create_msg(
        db_session, test_clinic.id, test_patient.id, status="queued", attempts=0
    )
    msg_m = await _create_msg(
        db_session,
        test_clinic.id,
        test_patient.id,
        channel="whatsapp",
        status="awaiting_manual",
        attempts=1,
    )
    msg_retrying = await _create_msg(
        db_session,
        test_clinic.id,
        test_patient.id,
        status="failed",
        attempts=2,
        max_attempts=5,
        next_attempt_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    msg_exhausted = await _create_msg(
        db_session,
        test_clinic.id,
        test_patient.id,
        status="failed",
        attempts=5,
        max_attempts=5,
    )
    msg_sending = await _create_msg(
        db_session, test_clinic.id, test_patient.id, status="sending", attempts=1
    )
    msg_sent = await _create_msg(
        db_session, test_clinic.id, test_patient.id, status="sent", attempts=1
    )

    r1 = await client.post(f"{BASE}/messages/{msg_q.id}/cancel", headers=auth_headers)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()["data"]
    assert d1["status"] == "skipped"
    assert d1["status_reason"] == "cancelled_by_user:"
    assert d1["skip_category"] == "cancelled"
    assert d1["triggered_by_user_id"] is not None

    r2 = await client.post(f"{BASE}/messages/{msg_m.id}/cancel", headers=auth_headers)
    assert r2.status_code == 200
    assert r2.json()["data"]["status"] == "skipped"
    assert r2.json()["data"]["status_reason"] == "cancelled_by_user:"

    # Retrying failed row (attempts < max_attempts) is cancellable and stops retries.
    r_retry = await client.post(f"{BASE}/messages/{msg_retrying.id}/cancel", headers=auth_headers)
    assert r_retry.status_code == 200, r_retry.text
    d_retry = r_retry.json()["data"]
    assert d_retry["status"] == "skipped"
    assert d_retry["status_reason"] == "cancelled_by_user:"
    assert d_retry["next_attempt_at"] is None

    # Exhausted failed row, in-flight sending row, and sent row cannot be cancelled.
    for blocked in (msg_exhausted, msg_sending, msg_sent):
        res_blocked = await client.post(
            f"{BASE}/messages/{blocked.id}/cancel", headers=auth_headers
        )
        assert res_blocked.status_code == 409


async def test_retry_and_cancel_require_logs_manage_and_tenant_scope(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg_failed = await _create_msg(
        db_session, test_clinic.id, test_patient.id, status="failed", attempts=1
    )
    msg_queued = await _create_msg(
        db_session, test_clinic.id, test_patient.id, status="queued", attempts=0
    )

    _, receptionist_headers = await _create_staff_headers(
        db_session, test_clinic.id, "receptionist"
    )
    _, dentist_headers = await _create_staff_headers(db_session, test_clinic.id, "dentist")

    for headers in (receptionist_headers, dentist_headers):
        assert (
            await client.post(f"{BASE}/messages/{msg_failed.id}/retry", headers=headers)
        ).status_code == 403
        assert (
            await client.post(f"{BASE}/messages/{msg_queued.id}/cancel", headers=headers)
        ).status_code == 403

    # Cross-clinic isolation returns 404
    other_clinic = Clinic(id=uuid4(), name="Foreign Clinic", tax_id="B77777777", settings={})
    db_session.add(other_clinic)
    await db_session.commit()
    foreign_msg = await _create_msg(db_session, other_clinic.id, status="failed")
    assert (
        await client.post(f"{BASE}/messages/{foreign_msg.id}/retry", headers=auth_headers)
    ).status_code == 404
    assert (
        await client.post(f"{BASE}/messages/{foreign_msg.id}/cancel", headers=auth_headers)
    ).status_code == 404


async def test_patient_consent_status_channels_and_permissions(
    client: AsyncClient, auth_headers, db_session, test_clinic
):
    opt_in = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    patient = await _create_patient(db_session, test_clinic.id, email=None, phone="+34600000333")
    prefs = NotificationPreference(
        clinic_id=test_clinic.id,
        patient_id=patient.id,
        email_enabled=True,
        whatsapp_enabled=True,
        whatsapp_opt_in_at=opt_in,
        sms_enabled=False,
        verified_consents={
            "whatsapp": NotificationService.contact_binding(patient, "+34600000333"),
            "appointment_reminder": False,
        },
        preferences={"welcome": False},
    )
    db_session.add(prefs)
    await db_session.commit()

    res = await client.get(f"{BASE}/patients/{patient.id}/consent-status", headers=auth_headers)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["do_not_contact"] is False
    assert data["has_verified_consents"] is True
    by_ch = {c["channel"]: c for c in data["channels"]}
    assert by_ch["email"]["status"] == "missing_contact"
    assert by_ch["whatsapp"]["status"] == "allowed"
    assert by_ch["whatsapp"]["opt_in_at"] is not None
    assert by_ch["sms"]["status"] == "blocked_by_patient"
    assert "welcome" in data["blocked_types"]
    assert "appointment_reminder" in data["blocked_types"]

    # Hygienist lacks notifications.preferences.read -> 403
    _, hyg_headers = await _create_staff_headers(db_session, test_clinic.id, "hygienist")
    assert (
        await client.get(f"{BASE}/patients/{patient.id}/consent-status", headers=hyg_headers)
    ).status_code == 403

    # Foreign patient -> 404
    other_clinic = Clinic(id=uuid4(), name="Foreign 2", tax_id="B66666666", settings={})
    db_session.add(other_clinic)
    await db_session.commit()
    foreign_p = await _create_patient(db_session, other_clinic.id)
    assert (
        await client.get(f"{BASE}/patients/{foreign_p.id}/consent-status", headers=auth_headers)
    ).status_code == 404


async def test_gateway_records_concrete_skip_detail_for_no_viable_channel(
    client: AsyncClient, auth_headers, db_session, test_clinic
):
    patient = await _create_patient(db_session, test_clinic.id, email=None, phone=None)
    msg = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_confirmation",
        context={"patient_name": "Alex Synthetic"},
        patient_id=patient.id,
        channels=["email"],
        force_send=True,
    )
    await db_session.commit()
    assert msg is not None
    assert msg.status == "skipped"
    assert msg.error_message == "no_viable_channel"
    assert (msg.context_data or {}).get("skip_detail") == "no_contact_address"

    detail_res = await client.get(f"{BASE}/messages/{msg.id}", headers=auth_headers)
    assert detail_res.status_code == 200
    assert detail_res.json()["data"]["status_reason"] == "no_contact_address"
    assert detail_res.json()["data"]["content"] is None
    assert detail_res.json()["data"]["content_unavailable_reason"] == "context_unavailable"


async def test_window_free_session_reply_records_opt_out_and_eligibility(
    db_session, test_clinic, monkeypatch
):
    from app.modules.notifications.channels import Channel

    class _FakeWindowFreeAdapter:
        channel = Channel.WHATSAPP
        adapter_name = "whatsapp_evolution"
        requires_provider_template = False
        requires_whatsapp_opt_in = False
        supports_session_replies = True
        session_window_free = True

        async def supports(self, db, clinic_id):
            return True

    class _FakeWindowedAdapter:
        channel = Channel.WHATSAPP
        adapter_name = "whatsapp_kapso"
        requires_provider_template = True
        requires_whatsapp_opt_in = False
        supports_session_replies = True
        session_window_free = False

        async def supports(self, db, clinic_id):
            return True

    window_free = _FakeWindowFreeAdapter()
    windowed = _FakeWindowedAdapter()

    async def _supporting(db, clinic_id, channel):
        return window_free if channel in (Channel.WHATSAPP, "whatsapp") else None

    monkeypatch.setattr(NotificationGateway, "_supporting_adapter", staticmethod(_supporting))

    patient = await _create_patient(db_session, test_clinic.id, email=None, phone="+34600000444")
    prefs = NotificationPreference(
        clinic_id=test_clinic.id,
        patient_id=patient.id,
        whatsapp_enabled=False,
    )
    db_session.add(prefs)
    await db_session.commit()

    # Window-free session reply with whatsapp_enabled=False records concrete skip_detail.
    skipped = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "reply",
        context={"patient_name": "Alex Synthetic"},
        patient_id=patient.id,
        channels=["whatsapp"],
        message_kind="session",
        body_text="Hola",
        force_send=True,
    )
    await db_session.commit()
    assert skipped is not None
    assert skipped.status == "skipped"
    assert skipped.error_message == "no_viable_channel"
    assert (skipped.context_data or {}).get("skip_detail") == "patient_opted_out_whatsapp"

    # check_dispatch_eligibility mirrors the same rules on retry/dispatch.
    session_msg = await _create_msg(
        db_session,
        test_clinic.id,
        patient.id,
        channel="whatsapp",
        template_key="reply",
        status="failed",
        to_address="+34600000444",
    )
    session_msg.message_kind = "session"
    await db_session.commit()

    assert (
        await NotificationGateway.check_dispatch_eligibility(db_session, session_msg, window_free)
        == "patient_opted_out_whatsapp"
    )
    # Windowed adapter with closed 24h window -> whatsapp_session_closed.
    assert (
        await NotificationGateway.check_dispatch_eligibility(db_session, session_msg, windowed)
        == "whatsapp_session_closed"
    )

    # Opening the 24h window lets a windowed adapter reply even with whatsapp_enabled=False.
    prefs.last_inbound_at = datetime.now(UTC) - timedelta(hours=1)
    await db_session.commit()
    assert (
        await NotificationGateway.check_dispatch_eligibility(db_session, session_msg, windowed)
        is None
    )

    # Enabling WhatsApp lets a window-free adapter reply even with no 24h window.
    prefs.last_inbound_at = None
    prefs.whatsapp_enabled = True
    await db_session.commit()
    assert (
        await NotificationGateway.check_dispatch_eligibility(db_session, session_msg, window_free)
        is None
    )


async def test_retry_appointment_email_preserves_calendar_attachment(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient, monkeypatch
):
    from app.core.email import email_service
    from app.core.email.providers.base import EmailResult, EmailStatus
    from app.modules.agenda.models import Appointment

    clinic_settings = await NotificationService.get_or_create_clinic_settings(
        db_session, test_clinic.id
    )
    clinic_settings.settings = {
        **(clinic_settings.settings or {}),
        "appointment_calendar": {"enabled": True},
    }
    dentist, _ = await _create_staff_headers(db_session, test_clinic.id, "dentist")
    start = datetime.now(UTC) + timedelta(days=2)
    appt = Appointment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        professional_id=dentist.id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="scheduled",
    )
    db_session.add(appt)
    await db_session.flush()

    failed_msg = await _create_msg(
        db_session,
        test_clinic.id,
        test_patient.id,
        channel="email",
        template_key="appointment_confirmation",
        status="failed",
        attempts=5,
        to_address=test_patient.email,
        context_data={
            "patient_name": f"{test_patient.first_name} {test_patient.last_name}",
            "appointment_id": str(appt.id),
            "locale": "es",
        },
    )

    retry_res = await client.post(f"{BASE}/messages/{failed_msg.id}/retry", headers=auth_headers)
    assert retry_res.status_code == 200, retry_res.text
    assert retry_res.json()["data"]["status"] == "queued"

    captured: list[dict] = []

    async def _fake_send_templated(**kwargs):
        captured.append(kwargs)
        return EmailResult(status=EmailStatus.SUCCESS, provider="smtp", message_id="cal-retry-1")

    monkeypatch.setattr(email_service, "send_templated", _fake_send_templated)
    await NotificationGateway.dispatch_outbox(db_session)

    assert len(captured) == 1
    attachments = captured[0].get("attachments") or []
    assert len(attachments) == 1
    assert attachments[0]["filename"].endswith(".ics")
    assert "text/calendar" in attachments[0]["mime_type"]


async def test_dispatch_strips_metadata_only_keys_after_retry_while_keeping_db_audit(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient, monkeypatch
):
    from app.modules.notifications.channels import AdapterResult, Channel, SendStatus

    captured_contexts: list[dict] = []

    class _CapturingAdapter:
        channel = Channel.EMAIL
        adapter_name = "capturing_email"
        requires_provider_template = False
        requires_whatsapp_opt_in = False

        async def supports(self, db, clinic_id):
            return True

        async def send(self, db, outbound):
            captured_contexts.append(dict(outbound.context))
            return AdapterResult(
                status=SendStatus.SENT,
                provider="capturing",
                provider_message_id="cap-1",
            )

    adapter = _CapturingAdapter()

    async def _supporting(db, clinic_id, channel):
        return adapter

    monkeypatch.setattr(NotificationGateway, "_supporting_adapter", staticmethod(_supporting))

    msg = await _create_msg(
        db_session,
        test_clinic.id,
        test_patient.id,
        channel="email",
        status="failed",
        attempts=5,
        max_attempts=5,
        context_data={
            "locale": "es",
            "patient_name": "Alex Synthetic",
            "clinic_name": "Demo",
            "skip_detail": "stale_skip",
            "channel_reasons": {"email": "stale"},
        },
    )

    msg_id = msg.id
    retry_res = await client.post(f"{BASE}/messages/{msg_id}/retry", headers=auth_headers)
    assert retry_res.status_code == 200, retry_res.text

    await NotificationGateway.dispatch_outbox(db_session)
    assert len(captured_contexts) == 1
    sent_ctx = captured_contexts[0]
    assert sent_ctx["patient_name"] == "Alex Synthetic"
    assert "_manual_actions" not in sent_ctx
    assert "skip_detail" not in sent_ctx
    assert "channel_reasons" not in sent_ctx

    # Stored row still preserves _manual_actions audit metadata.
    db_session.expire_all()
    saved = await db_session.get(CommunicationMessage, msg_id)
    assert saved is not None
    assert len((saved.context_data or {}).get("_manual_actions", [])) == 1


async def test_retry_clears_previous_delivery_fields_and_ignores_late_webhook(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient, monkeypatch
):
    from app.modules.notifications.channels import AdapterResult, Channel, SendStatus

    old_ts = datetime.now(UTC) - timedelta(hours=2)
    msg = await _create_msg(
        db_session,
        test_clinic.id,
        test_patient.id,
        channel="email",
        status="failed",
        attempts=5,
        max_attempts=5,
        provider_message_id="old-prov-msg-999",
        sent_at=old_ts,
        delivered_at=old_ts,
        error_message="delayed bounce",
    )

    msg_id = msg.id
    clinic_id = test_clinic.id
    retry_res = await client.post(f"{BASE}/messages/{msg_id}/retry", headers=auth_headers)
    assert retry_res.status_code == 200, retry_res.text
    body = retry_res.json()["data"]
    assert body["status"] == "queued"
    assert body["provider_message_id"] is None
    assert body["sent_at"] is None
    assert body["delivered_at"] is None

    # A late webhook for the old provider_message_id must not match or flip the queued row.
    late = await NotificationGateway.record_delivery_status(
        db_session, clinic_id, "old-prov-msg-999", "delivered"
    )
    assert late is None

    db_session.expire_all()
    still_queued = await db_session.get(CommunicationMessage, msg_id)
    assert still_queued is not None
    assert still_queued.status == "queued"

    class _SendAdapter:
        channel = Channel.EMAIL
        adapter_name = "send_email"
        requires_provider_template = False
        requires_whatsapp_opt_in = False

        async def supports(self, db, clinic_id):
            return True

        async def send(self, db, outbound):
            return AdapterResult(
                status=SendStatus.SENT,
                provider="smtp",
                provider_message_id="new-prov-msg-1000",
            )

    adapter = _SendAdapter()

    async def _supporting(db, clinic_id, channel):
        return adapter

    monkeypatch.setattr(NotificationGateway, "_supporting_adapter", staticmethod(_supporting))
    attempted = await NotificationGateway.dispatch_outbox(db_session)
    assert attempted == 1

    db_session.expire_all()
    sent_row = await db_session.get(CommunicationMessage, msg_id)
    assert sent_row is not None
    assert sent_row.status == "sent"
    assert sent_row.provider_message_id == "new-prov-msg-1000"
    assert sent_row.sent_at is not None


async def test_dispatch_one_checks_visit_skip_reason_only_once(
    db_session, test_clinic, test_patient, monkeypatch
):
    from app.modules.notifications import gateway as gateway_mod
    from app.modules.notifications.channels import AdapterResult, Channel, SendStatus

    calls = 0
    original_visit_skip = gateway_mod._visit_skip_reason

    async def _counting_visit_skip(db, msg):
        nonlocal calls
        calls += 1
        return await original_visit_skip(db, msg)

    class _NoopAdapter:
        channel = Channel.EMAIL
        adapter_name = "noop_email"
        requires_provider_template = False
        requires_whatsapp_opt_in = False

        async def supports(self, db, clinic_id):
            return True

        async def send(self, db, outbound):
            return AdapterResult(status=SendStatus.SENT, provider="noop", provider_message_id="n-1")

    adapter = _NoopAdapter()

    async def _supporting(db, clinic_id, channel):
        return adapter

    monkeypatch.setattr(gateway_mod, "_visit_skip_reason", _counting_visit_skip)
    monkeypatch.setattr(NotificationGateway, "_supporting_adapter", staticmethod(_supporting))

    msg = await _create_msg(
        db_session,
        test_clinic.id,
        test_patient.id,
        channel="email",
        status="queued",
        attempts=0,
        template_key="appointment_confirmation",
    )
    await NotificationGateway._dispatch_one(db_session, msg)
    assert calls == 1


async def test_has_template_context_preserves_empty_dict_behavior():
    from app.modules.notifications.message_detail import _has_template_context

    assert _has_template_context(None) is False
    assert _has_template_context({}) is True
    assert _has_template_context({"skip_detail": "do_not_contact"}) is False
    assert _has_template_context({"_manual_actions": [{"action": "cancel"}]}) is False
    assert _has_template_context({"patient_name": "Alex", "_manual_actions": []}) is True
