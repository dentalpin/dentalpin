"""Mapper registry — one mapper per DPMF entity type.

Create one registry per pipeline run. Mappers cache lookups across rows
of a file, including work deferred until budget finalisation. Unknown
entity types are preserved as raw entities.

Adding a new mapper:

1. Drop a module under ``mappers/`` with a class implementing
   ``async apply(ctx, *, entity_type, payload, raw, canonical_uuid,
   source_id, source_system)``.
2. Add it to :func:`build_mappers` below.
3. Ensure the target module is listed in
   ``MigrationImportModule.manifest['depends']`` (unless integration is
   runtime-tolerant like ``verifactu``).
"""

from __future__ import annotations

from .applied_treatment import AppliedTreatmentMapper
from .applied_treatment_phase import AppliedTreatmentPhaseMapper
from .appointment import AppointmentMapper
from .base import Mapper, MapperContext, MappingResolver, ProfessionalFilterOptions
from .budget import BudgetMapper
from .budget_line import BudgetLineMapper
from .catalog import CatalogItemMapper as TreatmentCatalogItemMapper
from .catalog_item import CatalogItemMapper
from .catalog_variant import CatalogVariantMapper
from .debt import DebtMapper
from .document import DocumentMapper
from .fiscal_document import FiscalDocumentMapper
from .fiscal_document_line import FiscalDocumentLineMapper
from .patient import PatientMapper
from .patient_alert import PatientAlertMapper
from .patient_client_link import PatientClientLinkMapper
from .payment import PaymentMapper
from .pharmacological_history import PharmacologicalHistoryMapper
from .professional import ProfessionalMapper
from .raw import RawEntityMapper
from .recall import RecallMapper
from .user import UserMapper


def build_mappers(line_mapper: BudgetLineMapper) -> dict[str, Mapper]:
    return {
        "patient": PatientMapper(),
        "professional": ProfessionalMapper(),
        "user": UserMapper(),
        "patient_document": DocumentMapper(),
        "payment": PaymentMapper(),
        "fiscal_document": FiscalDocumentMapper(),
        "fiscal_document_line": FiscalDocumentLineMapper(),
        "appointment": AppointmentMapper(),
        "treatment_catalog_item": TreatmentCatalogItemMapper(),
        "treatment_catalog_variant": CatalogVariantMapper(),
        "catalog_item": CatalogItemMapper(),
        "budget": BudgetMapper(),
        "budget_line": line_mapper,
        "applied_treatment": AppliedTreatmentMapper(),
        "applied_treatment_phase": AppliedTreatmentPhaseMapper(),
        "patient_client_link": PatientClientLinkMapper(),
        "patient_alert": PatientAlertMapper(),
        "pharmacological_history": PharmacologicalHistoryMapper(),
        "debt": DebtMapper(),
        "recall": RecallMapper(),
    }


__all__ = [
    "MapperContext",
    "MappingResolver",
    "ProfessionalFilterOptions",
    "RawEntityMapper",
    "build_mappers",
]
