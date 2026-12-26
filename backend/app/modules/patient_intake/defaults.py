"""Default Spanish form, based on the COEM health questionnaire.

The wording is the clinic's to approve: a clinic administrator publishes it
and may publish a newer version. The communication choices are not asked on
the tablet; they stay with the signed documents.
"""

from typing import Any

from app.core.pdf_letterhead import letterhead_overrides

from .schemas import FormDefinition

QUESTIONNAIRE_INTRO_ES = (
    "Rellena tus datos antes de pasar a consulta. Si no sabes algo, déjalo en blanco "
    "o marca «No lo sé». La doctora revisará tus respuestas contigo."
)


def clinic_identity(clinic: Any) -> tuple[str, str]:
    """Controller and data-protection contact suggested from the clinic profile.

    The clinic's letterhead (Settings > Billing > Letterhead) wins over its
    profile. Nothing here is clinic-specific: an administrator can edit both
    lines before publishing the form.
    """
    head = letterhead_overrides(clinic)
    name = head.get("name") or getattr(clinic, "name", "") or ""
    address = head.get("address") or ""
    native = getattr(clinic, "address", None)
    if not address and isinstance(native, dict):
        city_line = " ".join(filter(None, [native.get("postal_code"), native.get("city")]))
        address = ", ".join(filter(None, [native.get("street"), city_line]))
    tax_id = getattr(clinic, "tax_id", "") or ""
    parts = [name]
    if tax_id:
        parts.append(f"NIF {tax_id}")
    if address:
        parts.append(f"con domicilio en {address}")
    controller = ", ".join(p for p in parts if p)
    contact = head.get("email") or getattr(clinic, "email", "") or ""
    return controller, contact


def privacy_notice_es(controller: str, contact: str, dpo: str = "") -> str:
    """Short notice shown before the questionnaire; the full text is the signed document."""
    lines = [f"Responsable del tratamiento: {controller}."]
    if contact:
        lines.append(f"Contacto para protección de datos: {contact}.")
    if dpo:
        lines.append(f"Delegado de protección de datos: {dpo}.")
    lines += [
        "Finalidad y base legal: prestarle asistencia sanitaria dental y elaborar y custodiar su "
        "historia clínica (arts. 9.2.h y 6.1.c RGPD y Ley 41/2002); gestionar sus citas y avisarle "
        "de ellas; y facturar y cumplir las obligaciones fiscales. Los avisos por WhatsApp y el uso "
        "de su imagen solo se hacen si usted lo autoriza en un documento aparte.",
        "Destinatarios: laboratorios dentales y otros profesionales sanitarios cuando su "
        "tratamiento lo requiera, las administraciones cuando lo exija la ley y proveedores con las "
        "garantías del artículo 28 del RGPD. No se transfieren datos fuera del Espacio Económico "
        "Europeo, salvo las que pueda implicar el uso de WhatsApp si usted lo autoriza.",
        "Conservación: la historia clínica, como mínimo cinco años desde cada alta asistencial.",
        "Derechos: acceso, rectificación, supresión, oposición, limitación y portabilidad, "
        "dirigiéndose a la clínica; y reclamación ante la Agencia Española de Protección de Datos "
        "(www.aepd.es).",
        "La información completa está en el documento de protección de datos de la clínica, "
        "que se firma aparte.",
    ]
    return "\n".join(lines)


def default_form_definition(
    locale: str, version: int, controller: str, contact: str = "", dpo: str = ""
) -> FormDefinition:
    if locale != "es":
        raise ValueError("Only the Spanish default form is bundled")
    return FormDefinition(
        version=version,
        locale="es",
        questionnaire_intro=QUESTIONNAIRE_INTRO_ES,
        privacy_notice=privacy_notice_es(controller, contact, dpo),
        consent_texts={},
    )
