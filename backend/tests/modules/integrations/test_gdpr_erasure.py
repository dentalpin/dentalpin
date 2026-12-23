"""GDPR erasure: the patient's email leaves their webhook deliveries.

``budget.sent`` carries the patient's address as ``recipient_email``, and
``WebhookDelivery.payload`` is both the stored copy and the body the outbox
sends. Without an ``integrations`` contributor the erased address stayed in
the table and a still-queued delivery sent it to the receiver afterwards.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.core.email.encryption import encrypt_password
from app.core.erasure.registry import erasure_registry
from app.modules.gdpr.schemas import RetentionPolicyCreate
from app.modules.gdpr.service import ErasureService, RetentionService
from app.modules.integrations import IntegrationsModule
from app.modules.integrations import client as webhook_client
from app.modules.integrations.gateway import WebhookGateway
from app.modules.integrations.handlers import IntegrationsHandlers
from app.modules.integrations.models import WebhookDelivery, WebhookSubscription
from app.modules.patients.models import Patient

EMAIL = "erase.me@example.com"


@pytest_asyncio.fixture
async def integrations_registered() -> AsyncIterator[None]:
    """Mirror boot: the loader registers the active module's contributors."""
    erasure_registry.clear()
    erasure_registry.register_from(IntegrationsModule())
    yield
    erasure_registry.clear()


async def _budget_sent(db: AsyncSession, clinic_id, patient_id, email=EMAIL) -> None:
    """Queue a ``budget.sent`` delivery through the real handler."""
    await IntegrationsHandlers.on_budget_sent(
        {
            "clinic_id": str(clinic_id),
            "budget_id": str(uuid4()),
            "patient_id": str(patient_id),
            "budget_number": "BUD-2026-0001",
            "total": "100.00",
            "send_method": "email",
            "recipient_email": email,
            "custom_message": None,
        },
        db=db,
    )


async def _setup(db: AsyncSession, clinic_id) -> None:
    db.add(
        WebhookSubscription(
            clinic_id=clinic_id,
            target_url="https://example.com/hook",
            event_types=["budget.sent"],
            secret_encrypted=encrypt_password("whsec"),
        )
    )
    await db.flush()


async def _erase(db: AsyncSession, clinic: Clinic, patient: Patient, categories: list[str]):
    for cat in categories:
        await RetentionService.create(
            db, clinic.id, RetentionPolicyCreate(data_category=cat, retention_years=0)
        )
    return await ErasureService.execute(
        db, clinic.id, patient_id=patient.id, categories=categories, rationale="Art.17"
    )


async def _deliveries(db: AsyncSession, clinic_id) -> list[WebhookDelivery]:
    return list(
        (
            await db.execute(
                select(WebhookDelivery)
                .where(WebhookDelivery.clinic_id == clinic_id)
                .order_by(WebhookDelivery.created_at)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


@pytest.mark.asyncio
async def test_email_erasure_scrubs_queued_delivery_before_it_is_sent(
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    integrations_registered: None,
    monkeypatch,
):
    await _setup(db_session, test_clinic.id)
    await _budget_sent(db_session, test_clinic.id, test_patient.id)
    await db_session.commit()

    result = await _erase(db_session, test_clinic, test_patient, ["email"])

    assert {c.scope: c.status for c in result.coverage}.get("integrations") == "erased"
    (delivery,) = await _deliveries(db_session, test_clinic.id)
    assert delivery.payload["recipient_email"] is None
    # Scrubbed, not cancelled: the event still goes out.
    assert delivery.status == "queued"
    assert delivery.payload["budget_number"] == "BUD-2026-0001"

    sent: list[bytes] = []

    async def fake_post(url, body, headers):
        sent.append(body)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(webhook_client, "post_webhook", fake_post)
    assert await WebhookGateway.dispatch_outbox(db_session) == 1
    assert len(sent) == 1
    assert EMAIL not in sent[0].decode()
    assert json.loads(sent[0])["data"]["recipient_email"] is None


@pytest.mark.asyncio
async def test_email_erasure_scrubs_already_sent_delivery(
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    integrations_registered: None,
):
    await _setup(db_session, test_clinic.id)
    await _budget_sent(db_session, test_clinic.id, test_patient.id)
    (delivery,) = await _deliveries(db_session, test_clinic.id)
    delivery.status = "sent"
    await db_session.commit()

    await _erase(db_session, test_clinic, test_patient, ["email"])

    (delivery,) = await _deliveries(db_session, test_clinic.id)
    assert delivery.payload["recipient_email"] is None
    assert delivery.status == "sent"


@pytest.mark.asyncio
async def test_phone_only_erasure_and_other_patients_are_left_alone(
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    integrations_registered: None,
):
    await _setup(db_session, test_clinic.id)
    other = Patient(clinic_id=test_clinic.id, first_name="Other", last_name="Patient")
    db_session.add(other)
    await db_session.flush()
    await _budget_sent(db_session, test_clinic.id, test_patient.id)
    await _budget_sent(db_session, test_clinic.id, other.id, email="other@example.com")
    await db_session.commit()

    result = await _erase(db_session, test_clinic, test_patient, ["phone"])
    assert {c.scope: c.status for c in result.coverage}.get("integrations") == "not_applicable"
    emails = {d.payload["recipient_email"] for d in await _deliveries(db_session, test_clinic.id)}
    assert emails == {EMAIL, "other@example.com"}

    await _erase(db_session, test_clinic, test_patient, ["email"])
    by_patient = {
        d.payload["patient_id"]: d.payload["recipient_email"]
        for d in await _deliveries(db_session, test_clinic.id)
    }
    assert by_patient == {str(test_patient.id): None, str(other.id): "other@example.com"}
