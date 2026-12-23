"""Links between consent templates and the catalog treatments that call for them.

One template can serve several treatments and a treatment can have several
templates. A template without links never produces a "missing consent" row in
the inbox. The catalog is read here (``catalog`` is in ``manifest.depends``);
everything else about the inbox lives in ``consent_inbox.py``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import TreatmentCatalogItem

from .exceptions import ConsentValidationError
from .models import ConsentTemplate, ConsentTemplateTreatment, DocumentStatus, GeneratedDocument


def catalog_item_name(item: TreatmentCatalogItem, lang: str = "es") -> str:
    """Display name of a catalog item: requested language, then Spanish, then any."""
    names = item.names if isinstance(item.names, dict) else {}
    for key in (lang, "es", "en"):
        value = names.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for value in names.values():
        if isinstance(value, str) and value.strip():
            return value.strip()
    return item.internal_code


async def treatments_by_template(
    db: AsyncSession, clinic_id: uuid.UUID, template_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[dict[str, str]]]:
    """``{template_id: [{id, name}]}`` for the given templates, one query."""
    ids = list(template_ids)
    result: dict[uuid.UUID, list[dict[str, str]]] = {template_id: [] for template_id in ids}
    if not ids:
        return result
    rows = (
        await db.execute(
            select(ConsentTemplateTreatment.template_id, TreatmentCatalogItem)
            .join(
                TreatmentCatalogItem,
                TreatmentCatalogItem.id == ConsentTemplateTreatment.catalog_item_id,
            )
            .where(
                ConsentTemplateTreatment.clinic_id == clinic_id,
                ConsentTemplateTreatment.template_id.in_(ids),
                TreatmentCatalogItem.clinic_id == clinic_id,
                TreatmentCatalogItem.deleted_at.is_(None),
            )
        )
    ).all()
    for template_id, item in rows:
        result[template_id].append({"id": str(item.id), "name": catalog_item_name(item)})
    for names in result.values():
        names.sort(key=lambda entry: entry["name"].casefold())
    return result


async def consent_counts_by_template(
    db: AsyncSession, clinic_id: uuid.UUID, template_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """Consents created from each template (deleted ones excluded)."""
    ids = list(template_ids)
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(GeneratedDocument.template_id, func.count())
            .where(
                GeneratedDocument.clinic_id == clinic_id,
                GeneratedDocument.template_id.in_(ids),
                GeneratedDocument.status != DocumentStatus.DELETED,
            )
            .group_by(GeneratedDocument.template_id)
        )
    ).all()
    return {template_id: count for template_id, count in rows}


async def replace_template_treatments(
    db: AsyncSession,
    clinic_id: uuid.UUID,
    template: ConsentTemplate,
    catalog_item_ids: Iterable[uuid.UUID],
) -> list[dict[str, str]]:
    """Replace the whole list of treatments linked to ``template``.

    Only live catalog items of the same clinic are accepted; anything else is a
    422 and nothing changes.
    """
    wanted = list(dict.fromkeys(catalog_item_ids))
    if wanted:
        found = set(
            (
                await db.execute(
                    select(TreatmentCatalogItem.id).where(
                        TreatmentCatalogItem.clinic_id == clinic_id,
                        TreatmentCatalogItem.deleted_at.is_(None),
                        TreatmentCatalogItem.id.in_(wanted),
                    )
                )
            ).scalars()
        )
        if found != set(wanted):
            raise ConsentValidationError("Unknown treatment")
    await db.execute(
        delete(ConsentTemplateTreatment).where(
            ConsentTemplateTreatment.clinic_id == clinic_id,
            ConsentTemplateTreatment.template_id == template.id,
        )
    )
    for catalog_item_id in wanted:
        db.add(
            ConsentTemplateTreatment(
                id=uuid.uuid4(),
                clinic_id=clinic_id,
                template_id=template.id,
                catalog_item_id=catalog_item_id,
            )
        )
    await db.flush()
    return (await treatments_by_template(db, clinic_id, [template.id]))[template.id]
