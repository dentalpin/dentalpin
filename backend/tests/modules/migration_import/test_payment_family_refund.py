"""Refund of a family-split payment (#1450).

A ``PagoCli`` from a client linked to several patients is split into one
``Payment`` per patient. A later negative ``PagoCli`` (refund) of that
payment must be split across the same shares in the same ratios, so no
share ends up refunded beyond its own amount. A refund larger than what
is still refundable is dropped with a warning, mirroring the cap
``POST /payments/{id}/refunds`` enforces.

The payment is always applied before its refund here (DPMF order is a
separate concern).
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.core.auth.models import Clinic, User
from app.modules.migration_import.mappers.base import MapperContext, MappingResolver
from app.modules.migration_import.mappers.payment import PaymentMapper
from app.modules.migration_import.models import ImportJob, ImportWarning
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment, Refund


async def _bootstrap(db_session, n_patients: int) -> tuple[Clinic, User, list[Patient]]:
    clinic = Clinic(id=uuid4(), name="C", tax_id=f"B-{uuid4().hex[:8]}")
    admin = User(
        id=uuid4(),
        email=f"admin-{uuid4().hex[:8]}@test.local",
        password_hash="x",
        first_name="A",
        last_name="A",
    )
    db_session.add_all([clinic, admin])
    await db_session.flush()
    patients = [
        Patient(clinic_id=clinic.id, first_name=f"P{i}", last_name="Familia")
        for i in range(n_patients)
    ]
    db_session.add_all(patients)
    await db_session.flush()
    return clinic, admin, patients


async def _ctx(db_session, clinic_id: UUID, admin_id: UUID, job_id: UUID | None = None):
    if job_id is None:
        job = ImportJob(
            clinic_id=clinic_id,
            created_by=admin_id,
            status="executing",
            original_filename="t.dpm",
            file_path="/tmp/t.dpm",
            file_size=0,
        )
        db_session.add(job)
        await db_session.flush()
        job_id = job.id
    return MapperContext(
        db=db_session,
        clinic_id=clinic_id,
        job_id=job_id,
        resolver=MappingResolver(db=db_session, clinic_id=clinic_id, job_id=job_id),
        import_fiscal_compliance=False,
        created_by=admin_id,
    )


async def _apply(mapper: PaymentMapper, ctx: MapperContext, canonical: str, payload: dict):
    return await mapper.apply(
        ctx,
        entity_type="payment",
        payload=payload,
        raw={},
        canonical_uuid=canonical,
        source_id=canonical[:8],
        source_system="gesden",
    )


def _payment(client_uuid: str, amount: str) -> dict:
    return {
        "client_uuid": client_uuid,
        "amount": amount,
        "payment_kind": 1,
        "paid_on": "2024-03-01",
    }


def _refund(client_uuid: str, amount: str, related: str) -> dict:
    return {
        "client_uuid": client_uuid,
        "amount": f"-{amount}",
        "payment_kind": 1,
        "paid_on": "2024-03-05",
        "related_payment_uuid": related,
    }


async def _refunded_by_patient(db_session, clinic_id: UUID) -> dict[UUID, tuple[Decimal, Decimal]]:
    """patient_id → (paid, refunded)."""
    rows = await db_session.execute(
        select(
            Payment.patient_id,
            Payment.amount,
            func.coalesce(func.sum(Refund.amount), Decimal("0")),
        )
        .outerjoin(Refund, Refund.payment_id == Payment.id)
        .where(Payment.clinic_id == clinic_id)
        .group_by(Payment.id)
    )
    return {pid: (amt, refunded) for pid, amt, refunded in rows.all()}


async def _warning_codes(db_session, job_id: UUID) -> list[str]:
    rows = await db_session.execute(
        select(ImportWarning.code).where(ImportWarning.job_id == job_id)
    )
    return list(rows.scalars().all())


@pytest.mark.asyncio
async def test_full_refund_of_family_payment_is_split_like_the_payment(db_session) -> None:
    clinic, admin, (pa, pb) = await _bootstrap(db_session, 2)
    ctx = await _ctx(db_session, clinic.id, admin.id)
    client_uuid = str(uuid4())
    ctx.client_to_patients[client_uuid] = [pa.id, pb.id]
    mapper = PaymentMapper()
    pay_canonical = str(uuid4())

    await _apply(mapper, ctx, pay_canonical, _payment(client_uuid, "100.00"))
    await _apply(mapper, ctx, str(uuid4()), _refund(client_uuid, "100.00", pay_canonical))
    await db_session.flush()

    by_patient = await _refunded_by_patient(db_session, clinic.id)
    assert by_patient == {
        pa.id: (Decimal("50.00"), Decimal("50.00")),
        pb.id: (Decimal("50.00"), Decimal("50.00")),
    }
    assert "payment.refund_split_across_family" in await _warning_codes(db_session, ctx.job_id)


@pytest.mark.asyncio
async def test_partial_refunds_keep_ratio_and_never_exceed_a_share(db_session) -> None:
    """100.00 over three patients is 33.33 / 33.33 / 33.34. Two refunds
    of 50.00 refund it exactly, cent for cent; a third is over the cap
    and dropped. The second refund runs with a fresh resolver + mapper
    (a resumed job) so the shares come from the mapping table."""
    clinic, admin, patients = await _bootstrap(db_session, 3)
    ctx = await _ctx(db_session, clinic.id, admin.id)
    client_uuid = str(uuid4())
    ctx.client_to_patients[client_uuid] = [p.id for p in patients]
    pay_canonical = str(uuid4())

    await _apply(PaymentMapper(), ctx, pay_canonical, _payment(client_uuid, "100.00"))
    await _apply(PaymentMapper(), ctx, str(uuid4()), _refund(client_uuid, "50.00", pay_canonical))
    await db_session.flush()
    by_patient = await _refunded_by_patient(db_session, clinic.id)
    assert [by_patient[p.id] for p in patients] == [
        (Decimal("33.33"), Decimal("16.67")),
        (Decimal("33.33"), Decimal("16.67")),
        (Decimal("33.34"), Decimal("16.66")),
    ]

    resumed = await _ctx(db_session, clinic.id, admin.id, job_id=ctx.job_id)
    resumed.client_to_patients[client_uuid] = [p.id for p in patients]
    await _apply(
        PaymentMapper(), resumed, str(uuid4()), _refund(client_uuid, "50.00", pay_canonical)
    )
    await db_session.flush()
    by_patient = await _refunded_by_patient(db_session, clinic.id)
    assert [by_patient[p.id] for p in patients] == [
        (Decimal("33.33"), Decimal("33.33")),
        (Decimal("33.33"), Decimal("33.33")),
        (Decimal("33.34"), Decimal("33.34")),
    ]

    over = await _apply(
        PaymentMapper(), resumed, str(uuid4()), _refund(client_uuid, "0.01", pay_canonical)
    )
    await db_session.flush()
    assert over is None
    assert await _refunded_by_patient(db_session, clinic.id) == by_patient
    assert "payment.refund_exceeds_payment" in await _warning_codes(db_session, ctx.job_id)


@pytest.mark.asyncio
async def test_refund_above_single_payment_is_dropped_with_warning(db_session) -> None:
    """Same cap as ``POST /payments/{id}/refunds``: a refund larger than
    the payment is not recorded."""
    clinic, admin, (pa,) = await _bootstrap(db_session, 1)
    ctx = await _ctx(db_session, clinic.id, admin.id)
    client_uuid = str(uuid4())
    ctx.client_to_patients[client_uuid] = [pa.id]
    mapper = PaymentMapper()
    pay_canonical = str(uuid4())

    await _apply(mapper, ctx, pay_canonical, _payment(client_uuid, "100.00"))
    result = await _apply(mapper, ctx, str(uuid4()), _refund(client_uuid, "150.00", pay_canonical))
    await db_session.flush()

    assert result is None
    assert await _refunded_by_patient(db_session, clinic.id) == {
        pa.id: (Decimal("100.00"), Decimal("0"))
    }
    assert "payment.refund_exceeds_payment" in await _warning_codes(db_session, ctx.job_id)
