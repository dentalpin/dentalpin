"""#1789: AEAT registered the invoice but its answer was lost."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.verifactu.hook import VerifactuHook
from app.modules.verifactu.models import VerifactuCertificate, VerifactuRecord
from app.modules.verifactu.services import aeat_client, encryption, submission_queue

from .test_regenerate_record import (
    _seed_clinic,
    _seed_invoice,
    _seed_patient,
    _seed_settings,
    _seed_user,
)

# Shape from AEAT's RespuestaSuministro.xsd / SuministroInformacion.xsd.
DUPLICATE = """<Envelope><Body><RespuestaRegFactuSistemaFacturacion>
  <EstadoEnvio>Incorrecto</EstadoEnvio>
  <RespuestaLinea>
    <IDFactura><NumSerieFactura>FAC-2026-0001</NumSerieFactura></IDFactura>
    <EstadoRegistro>Incorrecto</EstadoRegistro>
    <CodigoErrorRegistro>3000</CodigoErrorRegistro>
    <DescripcionErrorRegistro>Registro de facturación duplicado.</DescripcionErrorRegistro>
    <RegistroDuplicado>
      <IdPeticionRegistroDuplicado>X1</IdPeticionRegistroDuplicado>
      <EstadoRegistroDuplicado>{state}</EstadoRegistroDuplicado>
    </RegistroDuplicado>
  </RespuestaLinea>
</RespuestaRegFactuSistemaFacturacion></Body></Envelope>"""


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lost_answer", "stored", "expected"),
    [
        (True, "Correcta", "accepted"),
        (True, "AceptadaConErrores", "accepted_with_errors"),
        (True, "Anulada", "rejected"),
        (False, "Correcta", "rejected"),
    ],
)
async def test_duplicate_answer(
    db_session: AsyncSession, monkeypatch, lost_answer: bool, stored: str, expected: str
):
    clinic = await _seed_clinic(db_session)
    user = await _seed_user(db_session, clinic)
    patient = await _seed_patient(db_session, clinic)
    await _seed_settings(db_session, clinic)
    invoice = await _seed_invoice(db_session, clinic, user, patient)
    db_session.add(
        VerifactuCertificate(
            clinic_id=clinic.id, pfx_encrypted=b"x", password_encrypted="x", is_active=True
        )
    )
    record = VerifactuRecord(
        id=uuid4(),
        clinic_id=clinic.id,
        invoice_id=invoice.id,
        record_type="alta",
        tipo_factura="F2",
        serie_numero="FAC-2026-0001",
        fecha_expedicion=date.today(),
        cuota_total=Decimal("0"),
        importe_total=Decimal("100"),
        huella="A" * 64,
        is_first_record=True,
        fecha_hora_huso_gen_registro=datetime.now(UTC),
        xml_payload="<x/>",
    )
    db_session.add(record)
    await db_session.commit()

    monkeypatch.setattr(encryption, "decrypt_bytes", lambda _: b"x")
    monkeypatch.setattr(encryption, "decrypt_password", lambda _: "x")

    async def lost(**_):
        raise aeat_client.AeatClientError("read timeout")

    async def duplicate(**_):
        return aeat_client.parse_response(DUPLICATE.format(state=stored))

    if lost_answer:
        monkeypatch.setattr(aeat_client, "submit", lost)
        await submission_queue.process_clinic(db_session, clinic.id)
        assert record.state == "failed_transient"
    monkeypatch.setattr(aeat_client, "submit", duplicate)
    await submission_queue.process_clinic(db_session, clinic.id)

    await db_session.refresh(record)
    assert record.state == expected
    can_issue, _ = await VerifactuHook().validate_before_issue(invoice, db_session)
    assert can_issue is (expected != "rejected")
