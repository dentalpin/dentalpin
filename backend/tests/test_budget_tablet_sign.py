"""Tests for in-clinic tablet signing of budgets (GG / #2006)."""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.core.events import event_bus
from app.core.events.types import EventType
from app.database import async_session_maker
from app.modules.budget.models import Budget, BudgetSignature, BudgetTabletSignLink
from app.modules.budget.tablet_sign import (
    BudgetTabletSignService,
    TabletSignConflictError,
    TabletSignNotFoundError,
    token_hash,
)
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory, VatType
from app.modules.patients.models import Patient

CLOSED_PUBLIC_BUDGET_FIELDS = {
    "clinic_name",
    "clinic_logo",
    "clinic_currency",
    "patient_name",
    "budget_number",
    "version",
    "valid_until",
    "items",
    "subtotal",
    "total_discount",
    "total_tax",
    "total",
    "has_installments",
    "signer_name",
    "relationship_to_patient",
    "locale",
}

CLOSED_PUBLIC_ITEM_FIELDS = {
    "treatment_name",
    "tooth_number",
    "quantity",
    "unit_price",
    "line_total",
    "net_line_total",
    "is_recurring",
}


def _drawn_signature_png() -> str:
    img = Image.new("RGBA", (320, 120), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    draw.line([(20, 80), (110, 30), (210, 90), (290, 45)], fill="#0f172a", width=4)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _blank_signature_png() -> str:
    img = Image.new("RGBA", (320, 120), (255, 255, 255, 0))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture(autouse=True)
def _configure_allowed_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tablet-sign URL generation independent of host ALLOWED_ORIGINS env."""
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "http://localhost:3000")


@pytest.fixture
async def tablet_sign_setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    """Create a clinic, patient, standard & recurring catalog items, and a draft budget."""
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = UUID(me.json()["data"]["user"]["id"])

    clinic = Clinic(
        id=uuid4(),
        name="Clínica Tablet Test",
        tax_id="B88888888",
        currency="EUR",
        timezone="Europe/Madrid",
        address={"street": "Calle Mayor 1", "city": "Madrid"},
        settings={"communication_language": "es"},
    )
    db_session.add(clinic)
    await db_session.flush()

    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=user_id,
            clinic_id=clinic.id,
            role="admin",
        )
    )

    # Create a hygienist user (has budget.read only, NOT budget.accept_in_clinic)
    hygienist = User(
        id=uuid4(),
        email=f"hygienist-{uuid4().hex[:8]}@example.com",
        password_hash=hash_password("Pass1234!"),
        first_name="Laura",
        last_name="Higienista",
        is_active=True,
    )
    db_session.add(hygienist)
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=hygienist.id,
            clinic_id=clinic.id,
            role="hygienist",
        )
    )

    vat_type = VatType(
        id=uuid4(),
        clinic_id=clinic.id,
        names={"es": "Exento", "en": "Exempt"},
        rate=0.0,
        is_default=True,
        is_system=True,
    )
    db_session.add(vat_type)
    await db_session.flush()

    category = TreatmentCategory(
        id=uuid4(),
        clinic_id=clinic.id,
        key="tablet_cat",
        names={"es": "General", "en": "General"},
        display_order=1,
        is_active=True,
        is_system=False,
    )
    db_session.add(category)
    await db_session.flush()

    item_std = TreatmentCatalogItem(
        id=uuid4(),
        clinic_id=clinic.id,
        category_id=category.id,
        internal_code="EMP-01",
        names={"es": "Empaste composite", "en": "Composite filling"},
        default_price=Decimal("95.00"),
        vat_type_id=vat_type.id,
        treatment_scope="whole_tooth",
        is_diagnostic=False,
        is_recurring=False,
        is_active=True,
        is_system=False,
    )
    item_rec = TreatmentCatalogItem(
        id=uuid4(),
        clinic_id=clinic.id,
        category_id=category.id,
        internal_code="ORT-CUOTA",
        names={"es": "Cuota ortodoncia mensual", "en": "Monthly orthodontics installment"},
        default_price=Decimal("120.00"),
        vat_type_id=vat_type.id,
        treatment_scope="general",
        is_diagnostic=False,
        is_recurring=True,
        is_active=True,
        is_system=False,
    )
    db_session.add_all([item_std, item_rec])

    patient = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Marta",
        last_name="Prueba",
        phone="+34600111222",
        email="marta.prueba@example.com",
        date_of_birth=date(1990, 5, 14),
    )
    db_session.add(patient)
    await db_session.commit()

    headers = {**auth_headers, "X-Clinic-ID": str(clinic.id)}
    hygienist_token = create_access_token(hygienist.id)
    hygienist_headers = {
        "Authorization": f"Bearer {hygienist_token}",
        "X-Clinic-ID": str(clinic.id),
    }

    create_resp = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": str(patient.id),
            "valid_until": (date.today() + timedelta(days=30)).isoformat(),
            "internal_notes": "CONFIDENTIAL INTERNAL NOTE",
            "patient_notes": "CONFIDENTIAL PATIENT NOTE",
            "global_discount_type": "percentage",
            "global_discount_value": 10,
            "items": [
                {
                    "catalog_item_id": str(item_std.id),
                    "quantity": 1,
                    "tooth_number": 16,
                },
                {
                    "catalog_item_id": str(item_rec.id),
                    "quantity": 6,
                },
            ],
        },
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    budget_data = create_resp.json()["data"]

    return {
        "clinic": clinic,
        "patient": patient,
        "item_std": item_std,
        "item_rec": item_rec,
        "budget_id": budget_data["id"],
        "budget_number": budget_data["budget_number"],
        "headers": headers,
        "hygienist_headers": hygienist_headers,
    }


@pytest.mark.asyncio
async def test_create_link_permissions_and_statuses(
    client: AsyncClient, db_session: AsyncSession, tablet_sign_setup: dict
):
    budget_id = tablet_sign_setup["budget_id"]
    headers = tablet_sign_setup["headers"]

    # Without budget.accept_in_clinic -> 403
    forbidden = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "patient"},
        headers=tablet_sign_setup["hygienist_headers"],
    )
    assert forbidden.status_code == 403

    # Draft budget -> 201
    res = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "patient"},
        headers=headers,
    )
    assert res.status_code == 201, res.text
    assert res.headers.get("cache-control") == "no-store"
    assert res.headers.get("referrer-policy") == "no-referrer"
    data = res.json()["data"]
    assert data["token"]
    assert f"/p/budget-sign#{data['token']}" in data["url"]
    assert data["qr_data_url"].startswith("data:image/png;base64,")
    assert data["signer_name"] == "Marta Prueba"
    assert data["relationship_to_patient"] == "patient"

    # Only hash is stored in DB, never the raw token
    row = (
        await db_session.execute(
            select(BudgetTabletSignLink).where(BudgetTabletSignLink.budget_id == UUID(budget_id))
        )
    ).scalar_one()
    assert row.token_hash == token_hash(data["token"])
    assert row.token_hash != data["token"]

    # Sent budget -> 201 and invalidates previous link
    send_res = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={"send_method": "manual"},
        headers=headers,
    )
    assert send_res.status_code == 200

    res2 = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "patient"},
        headers=headers,
    )
    assert res2.status_code == 201
    token1 = data["token"]
    token2 = res2.json()["data"]["token"]
    assert token1 != token2

    # First token is now invalidated (404)
    old_get = await client.get(
        "/api/v1/budget/public/tablet-sign/current",
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert old_get.status_code == 404

    # Second token works (200)
    new_get = await client.get(
        "/api/v1/budget/public/tablet-sign/current",
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert new_get.status_code == 200

    # Cancelled / accepted / expired budgets -> 409
    budget = await db_session.get(Budget, UUID(budget_id))
    assert budget is not None
    for blocked_status in ("accepted", "cancelled", "rejected", "expired"):
        budget.status = blocked_status
        await db_session.commit()
        blocked = await client.post(
            f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
            json={"relationship_to_patient": "patient"},
            headers=headers,
        )
        assert blocked.status_code == 409

    # Expired by valid_until date while still in draft -> 409
    budget.status = "draft"
    budget.valid_until = date.today() - timedelta(days=1)
    await db_session.commit()
    expired_res = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "patient"},
        headers=headers,
    )
    assert expired_res.status_code == 409


@pytest.mark.asyncio
async def test_signer_validation_and_multi_tenant_isolation(
    client: AsyncClient, db_session: AsyncSession, tablet_sign_setup: dict
):
    budget_id = tablet_sign_setup["budget_id"]
    headers = tablet_sign_setup["headers"]

    # Guardian without ID document -> 422
    no_doc = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "guardian", "signer_name": "Carmen Tutora"},
        headers=headers,
    )
    assert no_doc.status_code == 422

    # Representative without name -> 422
    no_name = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "representative", "signer_id_document": "12345678Z"},
        headers=headers,
    )
    assert no_name.status_code == 422

    # Guardian with name + ID doc (normalized) -> 201
    ok = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={
            "relationship_to_patient": "guardian",
            "signer_name": "Carmen Tutora",
            "signer_id_document": " 1234 5678-z ",
        },
        headers=headers,
    )
    assert ok.status_code == 201
    assert ok.json()["data"]["signer_id_document"] == "12345678-Z"

    # Another clinic (different tenant user) -> 404
    other_clinic = Clinic(id=uuid4(), name="Otra Clínica", tax_id="B77777777", currency="EUR")
    other_user = User(
        id=uuid4(),
        email=f"other-admin-{uuid4().hex[:8]}@example.com",
        password_hash=hash_password("Pass1234!"),
        first_name="Otro",
        last_name="Admin",
        is_active=True,
    )
    db_session.add_all([other_clinic, other_user])
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=other_user.id, clinic_id=other_clinic.id, role="admin")
    )
    await db_session.commit()

    other_token = create_access_token(other_user.id)
    other_headers = {"Authorization": f"Bearer {other_token}"}
    cross = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "patient"},
        headers=other_headers,
    )
    assert cross.status_code == 404


@pytest.mark.asyncio
async def test_public_payload_matches_closed_allowlist(
    client: AsyncClient, tablet_sign_setup: dict
):
    budget_id = tablet_sign_setup["budget_id"]
    headers = tablet_sign_setup["headers"]

    created = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={
            "relationship_to_patient": "guardian",
            "signer_name": "Carmen Tutora",
            "signer_id_document": "12345678Z",
        },
        headers=headers,
    )
    assert created.status_code == 201
    token = created.json()["data"]["token"]

    res = await client.get(
        "/api/v1/budget/public/tablet-sign/current",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    assert res.headers.get("cache-control") == "no-store"
    assert res.headers.get("referrer-policy") == "no-referrer"

    data = res.json()["data"]
    assert set(data.keys()) == CLOSED_PUBLIC_BUDGET_FIELDS
    assert len(data["items"]) == 2
    for item in data["items"]:
        assert set(item.keys()) == CLOSED_PUBLIC_ITEM_FIELDS

    # Explicitly confirm sensitive fields never appear
    raw_text = res.text
    assert "CONFIDENTIAL INTERNAL NOTE" not in raw_text
    assert "CONFIDENTIAL PATIENT NOTE" not in raw_text
    assert "+34600111222" not in raw_text
    assert "marta.prueba@example.com" not in raw_text
    assert "12345678Z" not in raw_text

    assert data["clinic_name"] == "Clínica Tablet Test"
    assert data["patient_name"] == "Marta Prueba"
    assert data["signer_name"] == "Carmen Tutora"
    assert data["relationship_to_patient"] == "guardian"
    assert data["has_installments"] is True


@pytest.mark.asyncio
async def test_public_sign_validation_end_to_end_and_pdf(
    client: AsyncClient, db_session: AsyncSession, tablet_sign_setup: dict
):
    budget_id = tablet_sign_setup["budget_id"]
    headers = tablet_sign_setup["headers"]

    created = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={
            "relationship_to_patient": "guardian",
            "signer_name": "Carmen Tutora",
            "signer_id_document": "87654321X",
        },
        headers=headers,
    )
    token = created.json()["data"]["token"]

    # Tampered token -> 404
    bad_tok = await client.post(
        "/api/v1/budget/public/tablet-sign/current/sign",
        json={"signature": _drawn_signature_png()},
        headers={"Authorization": f"Bearer {token}tampered"},
    )
    assert bad_tok.status_code == 404

    # Invalid signature (not PNG) -> 422
    not_png = await client.post(
        "/api/v1/budget/public/tablet-sign/current/sign",
        json={"signature": "data:image/jpeg;base64,/9j/4AAQ"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert not_png.status_code == 422

    # Blank PNG signature -> 422
    blank = await client.post(
        "/api/v1/budget/public/tablet-sign/current/sign",
        json={"signature": _blank_signature_png()},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert blank.status_code == 422

    # Oversized signature -> 422
    huge = "data:image/png;base64," + base64.b64encode(b"x" * (1024 * 1024 + 50)).decode("ascii")
    too_big = await client.post(
        "/api/v1/budget/public/tablet-sign/current/sign",
        json={"signature": huge},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert too_big.status_code == 422

    # Valid signature -> 200 and emits BUDGET_ACCEPTED
    captured_events: list[dict] = []

    async def _capture(payload: dict, *, db=None):
        captured_events.append(payload)

    event_bus.subscribe(EventType.BUDGET_ACCEPTED, _capture)
    try:
        signed = await client.post(
            "/api/v1/budget/public/tablet-sign/current/sign",
            json={"signature": _drawn_signature_png()},
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "TabletTestBrowser/1.0",
            },
        )
    finally:
        handlers = event_bus._handlers.get(EventType.BUDGET_ACCEPTED, [])
        if _capture in handlers:
            handlers.remove(_capture)

    assert signed.status_code == 200, signed.text
    assert signed.json()["data"]["signed"] is True

    # Verify DB state: accepted, accepted_via=in_clinic, signature + hash, link used
    db_session.expire_all()
    budget = await db_session.get(Budget, UUID(budget_id))
    assert budget is not None
    assert budget.status == "accepted"
    assert budget.accepted_via == "in_clinic"

    sig = (
        await db_session.execute(
            select(BudgetSignature).where(BudgetSignature.budget_id == UUID(budget_id))
        )
    ).scalar_one()
    assert sig.signed_by_name == "Carmen Tutora"
    assert sig.relationship_to_patient == "guardian"
    assert sig.signature_method == "drawn"
    assert sig.signature_data is not None
    assert sig.signature_data["png"].startswith("data:image/png;base64,")
    assert sig.signature_data["signer_id_document"] == "87654321X"
    assert sig.user_agent == "TabletTestBrowser/1.0"
    assert sig.document_hash and len(sig.document_hash) == 64

    assert len(captured_events) == 1
    assert captured_events[0]["accepted_via"] == "in_clinic"
    assert captured_events[0]["budget_id"] == budget_id

    # Signed PDF downloads cleanly
    pdf_res = await client.get(
        f"/api/v1/budget/budgets/{budget_id}/pdf/signed",
        headers=headers,
    )
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")

    # Reusing the link fails with 404/409
    reuse = await client.post(
        "/api/v1/budget/public/tablet-sign/current/sign",
        json={"signature": _drawn_signature_png()},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert reuse.status_code in (404, 409)


@pytest.mark.asyncio
async def test_expired_link_and_concurrent_sign(
    client: AsyncClient, db_session: AsyncSession, tablet_sign_setup: dict
):
    budget_id = tablet_sign_setup["budget_id"]
    headers = tablet_sign_setup["headers"]

    # Expired link -> 404 without signing
    created = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "patient"},
        headers=headers,
    )
    expired_token = created.json()["data"]["token"]
    link_row = (
        await db_session.execute(
            select(BudgetTabletSignLink).where(
                BudgetTabletSignLink.token_hash == token_hash(expired_token)
            )
        )
    ).scalar_one()
    link_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    exp_res = await client.post(
        "/api/v1/budget/public/tablet-sign/current/sign",
        json={"signature": _drawn_signature_png()},
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert exp_res.status_code in (404, 409)

    # Fresh link: two concurrent sign calls on separate DB sessions -> exactly one wins
    fresh = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/tablet-sign-link",
        json={"relationship_to_patient": "patient"},
        headers=headers,
    )
    assert fresh.status_code == 201
    await db_session.commit()
    token = fresh.json()["data"]["token"]
    png = _drawn_signature_png()

    async def _attempt() -> str:
        async with async_session_maker() as s:
            try:
                await BudgetTabletSignService.sign_public_budget(
                    s,
                    token=token,
                    signature_png=png,
                    ip_address="127.0.0.1",
                    user_agent="ConcurrentTest/1.0",
                )
                await s.commit()
                return "ok"
            except (TabletSignNotFoundError, TabletSignConflictError):
                await s.rollback()
                return "rejected"

    outcomes = await asyncio.gather(_attempt(), _attempt())
    assert sorted(outcomes) == ["ok", "rejected"]


@pytest.mark.asyncio
async def test_accept_in_clinic_optional_relationship_and_id_document(
    client: AsyncClient, db_session: AsyncSession, tablet_sign_setup: dict
):
    budget_id = tablet_sign_setup["budget_id"]
    headers = tablet_sign_setup["headers"]

    res = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/accept-in-clinic",
        json={
            "signer_name": "Pedro Representante",
            "relationship_to_patient": "representative",
            "signer_id_document": "99887766-a",
        },
        headers=headers,
    )
    assert res.status_code == 200, res.text

    sig = (
        await db_session.execute(
            select(BudgetSignature).where(BudgetSignature.budget_id == UUID(budget_id))
        )
    ).scalar_one()
    assert sig.relationship_to_patient == "representative"
    assert sig.signature_data == {"signer_id_document": "99887766-A"}
