"""The quote email names treatments in the message's language (#1209).

``budget_treatments_context`` resolved every catalog name through the
shared priority order, which starts with Spanish. The amounts and dates
around it already followed the locale the gateway renders in (#1133,
#1211), and the attached quote PDF picks ``names[locale]``, so an
English-speaking patient got an English email listing "Corona" next to a
PDF that said "Crown". These run the real handler, the manual send route
and the template, and check the name the patient reads.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.notifications.handlers import NotificationHandlers
from app.modules.notifications.models import CommunicationMessage, NotificationPreference
from app.modules.patients.models import Patient

from .test_email_amount_currency import _budget, _clinic_and_patient, _queued, _render


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("clinic_locale", "patient_locale", "expected", "absent"),
    [
        # The patient's preferred language wins over the clinic's.
        ("es", "en", "Crown", "Corona"),
        ("en", "es", "Corona", "Crown"),
        # No preference: the clinic's communication language.
        ("en", None, "Crown", "Corona"),
        ("es", None, "Corona", "Crown"),
    ],
)
async def test_budget_sent_names_treatments_in_the_message_locale(
    db_session: AsyncSession,
    clinic_locale: str,
    patient_locale: str | None,
    expected: str,
    absent: str,
) -> None:
    clinic, patient, user = await _clinic_and_patient(
        db_session, "EUR", clinic_locale, patient_locale
    )
    budget = await _budget(db_session, clinic, patient, user)

    await NotificationHandlers.on_budget_sent(
        {"clinic_id": str(clinic.id), "budget_id": str(budget.id), "send_method": "email"},
        db=db_session,
    )

    msg = await _queued(db_session, clinic, "budget_sent")
    ctx = msg.context_data
    assert ctx["locale"] == (patient_locale or clinic_locale)
    assert [t["name"] for t in ctx["treatments"]] == [expected]

    html = _render(msg)
    assert expected in html
    assert absent not in html


@pytest.mark.asyncio
async def test_manual_budget_send_names_treatments_in_the_patient_locale(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    """``POST /notifications/send`` builds the same treatments table."""
    test_patient.email = "pat@example.com"
    db_session.add(
        NotificationPreference(
            clinic_id=test_clinic.id, patient_id=test_patient.id, preferred_locale="en"
        )
    )
    user = User(
        email=f"names-{uuid4().hex[:8]}@test.com",
        password_hash="x",
        first_name="A",
        last_name="B",
    )
    db_session.add(user)
    await db_session.flush()
    budget = await _budget(db_session, test_clinic, test_patient, user)
    clinic_id, budget_id = test_clinic.id, budget.id

    response = await client.post(
        "/api/v1/notifications/send",
        json={"notification_type": "budget_sent", "budget_id": str(budget_id)},
        headers=auth_headers,
    )
    assert response.status_code in (200, 201), response.text

    msg = (
        await db_session.execute(
            select(CommunicationMessage).where(
                CommunicationMessage.clinic_id == clinic_id,
                CommunicationMessage.template_key == "budget_sent",
            )
        )
    ).scalar_one()
    assert msg.context_data["locale"] == "en"
    assert [t["name"] for t in msg.context_data["treatments"]] == ["Crown"]
