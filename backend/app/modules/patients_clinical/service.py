"""Service layer for patients_clinical.

Wraps CRUD for the seven tables plus two derived helpers:
* :meth:`PatientsClinicalService.build_medical_history` — aggregates
  medical_context + allergies + meds + diseases + surgeries into the
  legacy JSONB-shaped response for the form.
* :meth:`PatientsClinicalService.compute_alerts` — the former
  ``Patient.active_alerts`` property, moved here because alerts are
  now derived from normalized rows instead of a blob.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.list_query import PHONE_KEY_LENGTH, phone_search_key, search_condition
from app.modules.patients.models import Patient
from app.modules.patients.service import secondary_phone_match

from .models import (
    Allergy,
    EmergencyContact,
    LegalGuardian,
    MedicalContext,
    Medication,
    SurgicalHistory,
    SystemicDisease,
)


class StaleMedicalHistoryError(Exception):
    """The history changed after the caller loaded it."""


class PatientsClinicalService:
    """Static service: all methods take ``db`` + ``clinic_id`` explicitly."""

    # --- Medical context (1:1) -----------------------------------------

    @staticmethod
    async def get_medical_context(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> MedicalContext | None:
        result = await db.execute(
            select(MedicalContext).where(
                MedicalContext.clinic_id == clinic_id,
                MedicalContext.patient_id == patient_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def upsert_medical_context(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        data: dict[str, Any],
        user_id: UUID | None,
    ) -> MedicalContext:
        existing = await PatientsClinicalService.get_medical_context(db, clinic_id, patient_id)
        now = datetime.now(UTC)

        if existing is None:
            existing = MedicalContext(
                patient_id=patient_id,
                clinic_id=clinic_id,
                **data,
                last_updated_at=now,
                last_updated_by=user_id,
            )
            db.add(existing)
        else:
            for key, value in data.items():
                setattr(existing, key, value)
            existing.last_updated_at = now
            existing.last_updated_by = user_id

        await db.flush()
        return existing

    # --- Allergy -------------------------------------------------------

    @staticmethod
    async def list_allergies(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> list[Allergy]:
        result = await db.execute(
            select(Allergy)
            .where(
                Allergy.clinic_id == clinic_id,
                Allergy.patient_id == patient_id,
                Allergy.status == "active",
            )
            .order_by(Allergy.created_at)
        )
        return list(result.scalars())

    @staticmethod
    async def create_allergy(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, data: dict
    ) -> Allergy:
        allergy = Allergy(clinic_id=clinic_id, patient_id=patient_id, **data)
        db.add(allergy)
        await db.flush()
        return allergy

    @staticmethod
    async def get_allergy(db: AsyncSession, clinic_id: UUID, allergy_id: UUID) -> Allergy | None:
        result = await db.execute(
            select(Allergy).where(Allergy.clinic_id == clinic_id, Allergy.id == allergy_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update_allergy(db: AsyncSession, allergy: Allergy, data: dict) -> Allergy:
        for k, v in data.items():
            setattr(allergy, k, v)
        await db.flush()
        return allergy

    @staticmethod
    async def delete_allergy(db: AsyncSession, allergy: Allergy) -> None:
        # Soft-delete: the row stays for history; lists exclude it.
        allergy.status = "archived"
        await db.flush()

    # --- Medication ----------------------------------------------------

    @staticmethod
    async def list_medications(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> list[Medication]:
        result = await db.execute(
            select(Medication)
            .where(
                Medication.clinic_id == clinic_id,
                Medication.patient_id == patient_id,
                Medication.status == "active",
            )
            .order_by(Medication.created_at)
        )
        return list(result.scalars())

    @staticmethod
    async def create_medication(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, data: dict
    ) -> Medication:
        med = Medication(clinic_id=clinic_id, patient_id=patient_id, **data)
        db.add(med)
        await db.flush()
        return med

    @staticmethod
    async def get_medication(
        db: AsyncSession, clinic_id: UUID, medication_id: UUID
    ) -> Medication | None:
        result = await db.execute(
            select(Medication).where(
                Medication.clinic_id == clinic_id, Medication.id == medication_id
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update_medication(db: AsyncSession, med: Medication, data: dict) -> Medication:
        for k, v in data.items():
            setattr(med, k, v)
        await db.flush()
        return med

    @staticmethod
    async def delete_medication(db: AsyncSession, med: Medication) -> None:
        # Soft-delete: the row stays for history; lists exclude it.
        med.status = "archived"
        await db.flush()

    # --- Systemic disease ----------------------------------------------

    @staticmethod
    async def list_systemic_diseases(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> list[SystemicDisease]:
        result = await db.execute(
            select(SystemicDisease)
            .where(
                SystemicDisease.clinic_id == clinic_id,
                SystemicDisease.patient_id == patient_id,
                SystemicDisease.status == "active",
            )
            .order_by(SystemicDisease.created_at)
        )
        return list(result.scalars())

    @staticmethod
    async def create_systemic_disease(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, data: dict
    ) -> SystemicDisease:
        disease = SystemicDisease(clinic_id=clinic_id, patient_id=patient_id, **data)
        db.add(disease)
        await db.flush()
        return disease

    @staticmethod
    async def get_systemic_disease(
        db: AsyncSession, clinic_id: UUID, disease_id: UUID
    ) -> SystemicDisease | None:
        result = await db.execute(
            select(SystemicDisease).where(
                SystemicDisease.clinic_id == clinic_id, SystemicDisease.id == disease_id
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update_systemic_disease(
        db: AsyncSession, disease: SystemicDisease, data: dict
    ) -> SystemicDisease:
        for k, v in data.items():
            setattr(disease, k, v)
        await db.flush()
        return disease

    @staticmethod
    async def delete_systemic_disease(db: AsyncSession, disease: SystemicDisease) -> None:
        # Soft-delete: the row stays for history; lists exclude it.
        disease.status = "archived"
        await db.flush()

    # --- Surgical history ----------------------------------------------

    @staticmethod
    async def list_surgical_history(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> list[SurgicalHistory]:
        result = await db.execute(
            select(SurgicalHistory)
            .where(
                SurgicalHistory.clinic_id == clinic_id,
                SurgicalHistory.patient_id == patient_id,
                SurgicalHistory.status == "active",
            )
            .order_by(SurgicalHistory.created_at)
        )
        return list(result.scalars())

    @staticmethod
    async def create_surgical_history(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, data: dict
    ) -> SurgicalHistory:
        surgery = SurgicalHistory(clinic_id=clinic_id, patient_id=patient_id, **data)
        db.add(surgery)
        await db.flush()
        return surgery

    @staticmethod
    async def get_surgical_history(
        db: AsyncSession, clinic_id: UUID, surgery_id: UUID
    ) -> SurgicalHistory | None:
        result = await db.execute(
            select(SurgicalHistory).where(
                SurgicalHistory.clinic_id == clinic_id, SurgicalHistory.id == surgery_id
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update_surgical_history(
        db: AsyncSession, surgery: SurgicalHistory, data: dict
    ) -> SurgicalHistory:
        for k, v in data.items():
            setattr(surgery, k, v)
        await db.flush()
        return surgery

    @staticmethod
    async def delete_surgical_history(db: AsyncSession, surgery: SurgicalHistory) -> None:
        # Soft-delete: the row stays for history; lists exclude it.
        surgery.status = "archived"
        await db.flush()

    # --- Emergency contact (1:1) ---------------------------------------

    @staticmethod
    async def get_emergency_contact(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> EmergencyContact | None:
        result = await db.execute(
            select(EmergencyContact).where(
                EmergencyContact.clinic_id == clinic_id,
                EmergencyContact.patient_id == patient_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def upsert_emergency_contact(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, data: dict
    ) -> EmergencyContact:
        existing = await PatientsClinicalService.get_emergency_contact(db, clinic_id, patient_id)
        if existing is None:
            existing = EmergencyContact(patient_id=patient_id, clinic_id=clinic_id, **data)
            db.add(existing)
        else:
            for k, v in data.items():
                setattr(existing, k, v)
            # Revive: the PK is patient_id, so an archived row is reused.
            existing.status = "active"
        await db.flush()
        return existing

    @staticmethod
    async def delete_emergency_contact(db: AsyncSession, contact: EmergencyContact) -> None:
        # Soft-delete: the row stays for history; upserts revive it.
        contact.status = "archived"
        await db.flush()

    # --- Legal guardian (1:1) ------------------------------------------

    @staticmethod
    async def get_legal_guardian(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> LegalGuardian | None:
        result = await db.execute(
            select(LegalGuardian).where(
                LegalGuardian.clinic_id == clinic_id,
                LegalGuardian.patient_id == patient_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def upsert_legal_guardian(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, data: dict
    ) -> LegalGuardian:
        existing = await PatientsClinicalService.get_legal_guardian(db, clinic_id, patient_id)
        if existing is None:
            existing = LegalGuardian(patient_id=patient_id, clinic_id=clinic_id, **data)
            db.add(existing)
        else:
            for k, v in data.items():
                setattr(existing, k, v)
            # Revive: the PK is patient_id, so an archived row is reused.
            existing.status = "active"
        await db.flush()
        return existing

    @staticmethod
    async def delete_legal_guardian(db: AsyncSession, guardian: LegalGuardian) -> None:
        # Soft-delete: the row stays for history; upserts revive it.
        guardian.status = "archived"
        await db.flush()

    # --- Legal guardian lookup (candidates from patients + guardians) ---

    @staticmethod
    def _normalize_dni(value: str | None) -> str:
        if not value:
            return ""
        return re.sub(r"[\s\-.]", "", value).upper()

    @staticmethod
    def _normalize_phone(value: str | None) -> str:
        if not value:
            return ""
        digits = re.sub(r"\D", "", value)
        if not digits:
            return ""
        return digits[-PHONE_KEY_LENGTH:]

    @staticmethod
    def _normalize_name(value: str | None) -> str:
        if not value:
            return ""
        decomposed = unicodedata.normalize("NFKD", value)
        stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
        return " ".join(stripped.lower().split())

    @staticmethod
    def _mask_dni(value: str | None) -> str | None:
        if not value or not value.strip():
            return None
        cleaned = value.strip()
        if len(cleaned) <= 4:
            return "*" * len(cleaned)
        return "*" * (len(cleaned) - 4) + cleaned[-4:]

    @staticmethod
    def _format_patient_address(address: dict | None) -> str | None:
        if not isinstance(address, dict):
            return None
        parts = [
            str(address[k]).strip()
            for k in ("street", "postal_code", "city", "province", "country")
            if address.get(k) and str(address[k]).strip()
        ]
        if not parts:
            return None
        return ", ".join(parts)[:200]

    @staticmethod
    async def search_guardian_candidates(
        db: AsyncSession,
        clinic_id: UUID,
        q: str,
        *,
        exclude_patient_id: UUID | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Search non-archived patients and active guardians for reuse.

        Deduplicates by normalized DNI or (normalized name + phone), preferring
        the patient record when the same person appears in both sources.
        """
        cleaned_q = q.strip()
        if len(cleaned_q) < 2:
            return []

        norm_dni_q = PatientsClinicalService._normalize_dni(cleaned_q)
        phone_key = phone_search_key(cleaned_q)
        fetch_cap = max(limit * 3, 30)

        # 1. Non-archived patients in the clinic
        patient_fields = (
            Patient.first_name,
            Patient.last_name,
            Patient.phone,
            Patient.national_id,
            func.concat(Patient.first_name, " ", Patient.last_name),
        )
        p_cond = search_condition(cleaned_q, patient_fields, phone_column=Patient.phone)
        p_clauses = [p_cond] if p_cond is not None else []
        if phone_key is not None:
            p_clauses.append(secondary_phone_match(phone_key))
        if len(norm_dni_q) >= 2:
            norm_pat_dni = func.upper(
                func.regexp_replace(func.coalesce(Patient.national_id, ""), r"[\s\-.]", "", "g")
            )
            p_clauses.append(norm_pat_dni.contains(norm_dni_q, autoescape=True))

        p_query = (
            select(Patient)
            .where(
                Patient.clinic_id == clinic_id,
                Patient.status != "archived",
                or_(*p_clauses),
            )
            .order_by(Patient.last_name.asc(), Patient.first_name.asc())
            .limit(fetch_cap)
        )
        if exclude_patient_id is not None:
            p_query = p_query.where(Patient.id != exclude_patient_id)
        patients = list((await db.execute(p_query)).scalars().all())

        # 2. Active guardians written on other non-archived patients
        guardian_fields = (
            LegalGuardian.name,
            LegalGuardian.phone,
            LegalGuardian.dni,
        )
        g_cond = search_condition(cleaned_q, guardian_fields, phone_column=LegalGuardian.phone)
        g_clauses = [g_cond] if g_cond is not None else []
        if len(norm_dni_q) >= 2:
            norm_guard_dni = func.upper(
                func.regexp_replace(func.coalesce(LegalGuardian.dni, ""), r"[\s\-.]", "", "g")
            )
            g_clauses.append(norm_guard_dni.contains(norm_dni_q, autoescape=True))

        g_query = (
            select(LegalGuardian)
            .join(Patient, Patient.id == LegalGuardian.patient_id)
            .where(
                LegalGuardian.clinic_id == clinic_id,
                LegalGuardian.status == "active",
                Patient.clinic_id == clinic_id,
                Patient.status != "archived",
                or_(*g_clauses),
            )
            .order_by(LegalGuardian.name.asc())
            .limit(fetch_cap)
        )
        if exclude_patient_id is not None:
            g_query = g_query.where(LegalGuardian.patient_id != exclude_patient_id)
        guardians = list((await db.execute(g_query)).scalars().all())

        # 3. Merge and deduplicate (patient record wins on conflict)
        seen_dnis: set[str] = set()
        seen_name_phones: set[tuple[str, str]] = set()
        results: list[dict[str, Any]] = []

        for p in patients:
            full_name = p.full_name.strip()
            norm_dni = PatientsClinicalService._normalize_dni(p.national_id)
            norm_name = PatientsClinicalService._normalize_name(full_name)
            norm_phones = {PatientsClinicalService._normalize_phone(p.phone)}
            if isinstance(p.secondary_phones, list):
                for entry in p.secondary_phones:
                    if isinstance(entry, dict) and entry.get("number"):
                        norm_phones.add(
                            PatientsClinicalService._normalize_phone(str(entry["number"]))
                        )
            norm_phones.discard("")

            if norm_dni:
                seen_dnis.add(norm_dni)
            if norm_name:
                for ph in norm_phones:
                    seen_name_phones.add((norm_name, ph))

            results.append(
                {
                    "source": "patient",
                    "source_id": p.id,
                    "name": full_name,
                    "dni_masked": PatientsClinicalService._mask_dni(p.national_id),
                    "phone": p.phone,
                }
            )
            if len(results) >= limit:
                return results

        for g in guardians:
            norm_dni = PatientsClinicalService._normalize_dni(g.dni)
            norm_name = PatientsClinicalService._normalize_name(g.name)
            norm_phone = PatientsClinicalService._normalize_phone(g.phone)

            if norm_dni and norm_dni in seen_dnis:
                continue
            if norm_name and norm_phone and (norm_name, norm_phone) in seen_name_phones:
                continue

            if norm_dni:
                seen_dnis.add(norm_dni)
            if norm_name and norm_phone:
                seen_name_phones.add((norm_name, norm_phone))

            results.append(
                {
                    "source": "guardian",
                    "source_id": g.patient_id,
                    "name": g.name.strip(),
                    "dni_masked": PatientsClinicalService._mask_dni(g.dni),
                    "phone": g.phone,
                }
            )
            if len(results) >= limit:
                return results

        return results

    @staticmethod
    async def get_guardian_candidate_detail(
        db: AsyncSession,
        clinic_id: UUID,
        source: Literal["patient", "guardian"],
        source_id: UUID,
    ) -> dict[str, Any] | None:
        """Return full unmasked fields for a selected guardian candidate."""
        if source == "patient":
            patient = (
                await db.execute(
                    select(Patient).where(
                        Patient.clinic_id == clinic_id,
                        Patient.id == source_id,
                        Patient.status != "archived",
                    )
                )
            ).scalar_one_or_none()
            if patient is None:
                return None
            return {
                "source": "patient",
                "source_id": patient.id,
                "name": patient.full_name.strip(),
                "dni": patient.national_id,
                "phone": patient.phone,
                "email": patient.email,
                "address": PatientsClinicalService._format_patient_address(patient.address),
            }

        guardian = (
            await db.execute(
                select(LegalGuardian)
                .join(Patient, Patient.id == LegalGuardian.patient_id)
                .where(
                    LegalGuardian.clinic_id == clinic_id,
                    LegalGuardian.patient_id == source_id,
                    LegalGuardian.status == "active",
                    Patient.clinic_id == clinic_id,
                    Patient.status != "archived",
                )
            )
        ).scalar_one_or_none()
        if guardian is None:
            return None
        return {
            "source": "guardian",
            "source_id": guardian.patient_id,
            "name": guardian.name.strip(),
            "dni": guardian.dni,
            "phone": guardian.phone,
            "email": guardian.email,
            "address": guardian.address,
        }

    # --- Family bulk legal-guardian apply (A) + derived family (C0) ----

    @staticmethod
    def _is_same_guardian(existing: LegalGuardian, data: dict[str, Any]) -> bool:
        """Determine whether ``existing`` represents the same person as ``data``.

        Normalized DNI takes precedence when both sides provide one. When at
        least one side has no DNI, normalized name + normalized phone match.
        """
        ex_dni = PatientsClinicalService._normalize_dni(existing.dni)
        new_dni = PatientsClinicalService._normalize_dni(data.get("dni"))
        if ex_dni and new_dni:
            return ex_dni == new_dni

        ex_name = PatientsClinicalService._normalize_name(existing.name)
        new_name = PatientsClinicalService._normalize_name(data.get("name"))
        ex_phone = PatientsClinicalService._normalize_phone(existing.phone)
        new_phone = PatientsClinicalService._normalize_phone(data.get("phone"))
        return bool(
            ex_name
            and new_name
            and ex_phone
            and new_phone
            and ex_name == new_name
            and ex_phone == new_phone
        )

    @staticmethod
    def _normalize_address_key(address: dict | None) -> tuple[str, str] | None:
        """Return (normalized_street, normalized_postal_or_city) for suggestion matching."""
        if not isinstance(address, dict):
            return None
        street = PatientsClinicalService._normalize_name(address.get("street"))
        if not street:
            return None
        postal = re.sub(r"\s+", "", str(address.get("postal_code") or "")).lower()
        city = PatientsClinicalService._normalize_name(address.get("city"))
        return (street, postal or city)

    @staticmethod
    def _patient_normalized_phones(patient: Patient) -> set[str]:
        phones: set[str] = set()
        main = PatientsClinicalService._normalize_phone(patient.phone)
        if main:
            phones.add(main)
        if isinstance(patient.secondary_phones, list):
            for entry in patient.secondary_phones:
                if isinstance(entry, dict) and entry.get("number"):
                    sec = PatientsClinicalService._normalize_phone(str(entry["number"]))
                    if sec:
                        phones.add(sec)
        return phones

    @staticmethod
    async def apply_legal_guardian_bulk(
        db: AsyncSession,
        clinic_id: UUID,
        patient_ids: list[UUID],
        guardian_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Apply a legal guardian to up to 10 clinic patients in one transaction.

        - Missing or archived or other-clinic patient -> ``not_found``.
        - No guardian or archived guardian -> creates / revives -> ``applied``.
        - Active guardian matching the same person -> untouched -> ``same``.
        - Active guardian for a different person -> untouched -> ``has_other``.
        """
        # Deduplicate while preserving caller order
        ordered_ids: list[UUID] = list(dict.fromkeys(patient_ids))

        # Lock clinic patients in deterministic ID order to avoid concurrent races
        locked_rows = (
            (
                await db.execute(
                    select(Patient)
                    .where(
                        Patient.clinic_id == clinic_id,
                        Patient.id.in_(ordered_ids),
                        Patient.status != "archived",
                    )
                    .order_by(Patient.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        valid_ids = {p.id for p in locked_rows}

        guardians_by_pid: dict[UUID, LegalGuardian] = {}
        if valid_ids:
            existing_guardians = (
                (
                    await db.execute(
                        select(LegalGuardian).where(
                            LegalGuardian.clinic_id == clinic_id,
                            LegalGuardian.patient_id.in_(valid_ids),
                        )
                    )
                )
                .scalars()
                .all()
            )
            guardians_by_pid = {g.patient_id: g for g in existing_guardians}

        results: list[dict[str, Any]] = []
        applied_count = 0
        same_count = 0
        skipped_count = 0
        not_found_count = 0

        for pid in ordered_ids:
            if pid not in valid_ids:
                not_found_count += 1
                results.append(
                    {
                        "patient_id": pid,
                        "status": "not_found",
                        "existing_guardian_name": None,
                    }
                )
                continue

            existing = guardians_by_pid.get(pid)
            if existing is None:
                row = LegalGuardian(
                    patient_id=pid,
                    clinic_id=clinic_id,
                    status="active",
                    **guardian_data,
                )
                db.add(row)
                applied_count += 1
                results.append(
                    {
                        "patient_id": pid,
                        "status": "applied",
                        "existing_guardian_name": None,
                    }
                )
            elif existing.status != "active":
                for k, v in guardian_data.items():
                    setattr(existing, k, v)
                existing.status = "active"
                applied_count += 1
                results.append(
                    {
                        "patient_id": pid,
                        "status": "applied",
                        "existing_guardian_name": None,
                    }
                )
            elif PatientsClinicalService._is_same_guardian(existing, guardian_data):
                same_count += 1
                results.append(
                    {
                        "patient_id": pid,
                        "status": "same",
                        "existing_guardian_name": None,
                    }
                )
            else:
                skipped_count += 1
                results.append(
                    {
                        "patient_id": pid,
                        "status": "has_other",
                        "existing_guardian_name": existing.name,
                    }
                )

        await db.flush()
        return {
            "results": results,
            "applied_count": applied_count,
            "same_count": same_count,
            "skipped_count": skipped_count,
            "not_found_count": not_found_count,
        }

    @staticmethod
    async def get_patient_family(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
    ) -> dict[str, Any] | None:
        """Return derived siblings (same normalized guardian DNI) and phone/address suggestions.

        All queries are strictly filtered by ``clinic_id`` and DNIs are masked.
        """
        origin = (
            await db.execute(
                select(Patient).where(
                    Patient.clinic_id == clinic_id,
                    Patient.id == patient_id,
                    Patient.status != "archived",
                )
            )
        ).scalar_one_or_none()
        if origin is None:
            return None

        origin_guardian = await PatientsClinicalService.get_legal_guardian(
            db, clinic_id, patient_id
        )
        if origin_guardian is not None and origin_guardian.status != "active":
            origin_guardian = None

        current_guardian_summary: dict[str, Any] | None = None
        norm_origin_guardian_dni = ""
        if origin_guardian is not None:
            norm_origin_guardian_dni = PatientsClinicalService._normalize_dni(origin_guardian.dni)
            # Check if the current guardian also matches a patient record in this clinic
            matched_patient_id: UUID | None = None
            if norm_origin_guardian_dni:
                norm_pat_dni = func.upper(
                    func.regexp_replace(func.coalesce(Patient.national_id, ""), r"[\s\-.]", "", "g")
                )
                matched_patient_id = (
                    await db.execute(
                        select(Patient.id)
                        .where(
                            Patient.clinic_id == clinic_id,
                            Patient.status != "archived",
                            Patient.id != patient_id,
                            norm_pat_dni == norm_origin_guardian_dni,
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
            current_guardian_summary = {
                "name": origin_guardian.name,
                "relationship": origin_guardian.relationship,
                "dni_masked": PatientsClinicalService._mask_dni(origin_guardian.dni),
                "phone": origin_guardian.phone,
                "email": origin_guardian.email,
                "address": origin_guardian.address,
                "matched_patient_id": matched_patient_id,
            }

        # 1. Derived siblings: other non-archived patients in the clinic with the
        #    same normalized guardian DNI.
        derived_siblings: list[dict[str, Any]] = []
        derived_ids: set[UUID] = set()
        if norm_origin_guardian_dni:
            norm_g_dni = func.upper(
                func.regexp_replace(func.coalesce(LegalGuardian.dni, ""), r"[\s\-.]", "", "g")
            )
            derived_rows = (
                await db.execute(
                    select(Patient, LegalGuardian)
                    .join(LegalGuardian, LegalGuardian.patient_id == Patient.id)
                    .where(
                        Patient.clinic_id == clinic_id,
                        Patient.status != "archived",
                        Patient.id != patient_id,
                        LegalGuardian.clinic_id == clinic_id,
                        LegalGuardian.status == "active",
                        norm_g_dni == norm_origin_guardian_dni,
                    )
                    .order_by(Patient.last_name.asc(), Patient.first_name.asc())
                    .limit(20)
                )
            ).all()
            for sibling, guardian in derived_rows:
                derived_ids.add(sibling.id)
                derived_siblings.append(
                    {
                        "patient_id": sibling.id,
                        "first_name": sibling.first_name,
                        "last_name": sibling.last_name,
                        "full_name": sibling.full_name.strip(),
                        "date_of_birth": sibling.date_of_birth,
                        "phone": sibling.phone,
                        "guardian_name": guardian.name,
                        "guardian_dni_masked": PatientsClinicalService._mask_dni(guardian.dni),
                        "guardian_relationship": guardian.relationship,
                        "match_reason": "same_guardian_dni",
                        "is_suggestion": False,
                    }
                )

        # 2. Suggestions by same normalized phone or same normalized address
        origin_phones = PatientsClinicalService._patient_normalized_phones(origin)
        origin_addr_key = PatientsClinicalService._normalize_address_key(origin.address)

        suggestions: list[dict[str, Any]] = []
        if origin_phones or origin_addr_key is not None:
            candidate_clauses = []
            for ph in origin_phones:
                norm_pat_phone = func.right(
                    func.regexp_replace(func.coalesce(Patient.phone, ""), r"\D", "", "g"),
                    PHONE_KEY_LENGTH,
                )
                candidate_clauses.append(norm_pat_phone == ph)
                candidate_clauses.append(secondary_phone_match(ph))

            if origin_addr_key is not None:
                # Match in SQL before applying the candidate limit.  Use the
                # same folded whitespace and accents as the Python verifier.
                def folded_address_part(key: str):
                    value = func.coalesce(Patient.address[key].astext, "")
                    return func.trim(func.regexp_replace(func.search_fold(value), r"\s+", " ", "g"))

                origin_postal = re.sub(
                    r"\s+", "", str(origin.address.get("postal_code") or "")
                ).lower()
                if origin_postal:
                    locality = func.regexp_replace(
                        func.lower(func.coalesce(Patient.address["postal_code"].astext, "")),
                        r"\s+",
                        "",
                        "g",
                    )
                else:
                    locality = folded_address_part("city")
                candidate_clauses.append(
                    and_(
                        folded_address_part("street") == origin_addr_key[0],
                        locality == origin_addr_key[1],
                    )
                )

            cand_query = (
                select(Patient)
                .where(
                    Patient.clinic_id == clinic_id,
                    Patient.status != "archived",
                    Patient.id != patient_id,
                    or_(*candidate_clauses),
                )
                .order_by(Patient.last_name.asc(), Patient.first_name.asc())
                .limit(50)
            )
            if derived_ids:
                cand_query = cand_query.where(Patient.id.notin_(derived_ids))

            candidates = list((await db.execute(cand_query)).scalars().all())
            matched_candidates: list[
                tuple[Patient, list[Literal["same_phone", "same_address"]]]
            ] = []
            for cand in candidates:
                reasons: list[Literal["same_phone", "same_address"]] = []
                if origin_phones and (
                    origin_phones & PatientsClinicalService._patient_normalized_phones(cand)
                ):
                    reasons.append("same_phone")
                if origin_addr_key is not None:
                    cand_addr = cand.address if isinstance(cand.address, dict) else {}
                    cand_street = PatientsClinicalService._normalize_name(cand_addr.get("street"))
                    if origin_postal:
                        cand_locality = re.sub(
                            r"\s+", "", str(cand_addr.get("postal_code") or "")
                        ).lower()
                    else:
                        cand_locality = PatientsClinicalService._normalize_name(
                            cand_addr.get("city")
                        )
                    if cand_street == origin_addr_key[0] and cand_locality == origin_addr_key[1]:
                        reasons.append("same_address")
                if reasons:
                    matched_candidates.append((cand, reasons))
                if len(matched_candidates) >= 20:
                    break

            if matched_candidates:
                cand_ids = [c.id for c, _ in matched_candidates]
                cand_guardians = {
                    g.patient_id: g
                    for g in (
                        await db.execute(
                            select(LegalGuardian).where(
                                LegalGuardian.clinic_id == clinic_id,
                                LegalGuardian.patient_id.in_(cand_ids),
                                LegalGuardian.status == "active",
                            )
                        )
                    )
                    .scalars()
                    .all()
                }
                for cand, reasons in matched_candidates:
                    g = cand_guardians.get(cand.id)
                    suggestions.append(
                        {
                            "patient_id": cand.id,
                            "first_name": cand.first_name,
                            "last_name": cand.last_name,
                            "full_name": cand.full_name.strip(),
                            "date_of_birth": cand.date_of_birth,
                            "phone": cand.phone,
                            "guardian_name": g.name if g else None,
                            "guardian_dni_masked": (
                                PatientsClinicalService._mask_dni(g.dni) if g else None
                            ),
                            "guardian_phone": g.phone if g else None,
                            "guardian_relationship": g.relationship if g else None,
                            "match_reasons": reasons,
                            "is_suggestion": True,
                        }
                    )

        return {
            "patient_id": origin.id,
            "current_guardian": current_guardian_summary,
            "derived_siblings": derived_siblings,
            "suggestions": suggestions,
        }

    # --- Aggregated views ----------------------------------------------

    @staticmethod
    async def _medical_history_version(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> str:
        """Changes whenever any active row or the context changes, whoever
        writes it, so no endpoint has to remember to bump a counter."""
        parts: list[str] = []
        for model in (Allergy, Medication, SystemicDisease, SurgicalHistory):
            rows = await db.execute(
                select(model.id, model.updated_at).where(
                    model.clinic_id == clinic_id,
                    model.patient_id == patient_id,
                    model.status == "active",
                )
            )
            parts += [f"{row.id}{row.updated_at.timestamp()}" for row in rows]
        context = await db.scalar(
            select(MedicalContext.updated_at).where(
                MedicalContext.clinic_id == clinic_id, MedicalContext.patient_id == patient_id
            )
        )
        parts.append(str(context.timestamp()) if context else "-")
        return hashlib.sha256("|".join(sorted(parts)).encode()).hexdigest()[:32]

    @staticmethod
    async def build_medical_history(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> dict:
        """Return the legacy JSONB-shaped medical history payload."""
        context = await PatientsClinicalService.get_medical_context(db, clinic_id, patient_id)
        allergies = await PatientsClinicalService.list_allergies(db, clinic_id, patient_id)
        medications = await PatientsClinicalService.list_medications(db, clinic_id, patient_id)
        diseases = await PatientsClinicalService.list_systemic_diseases(db, clinic_id, patient_id)
        surgeries = await PatientsClinicalService.list_surgical_history(db, clinic_id, patient_id)

        ctx: dict[str, Any] = {}
        if context is not None:
            ctx = {
                "is_pregnant": context.is_pregnant,
                "pregnancy_week": context.pregnancy_week,
                "is_lactating": context.is_lactating,
                "is_on_anticoagulants": context.is_on_anticoagulants,
                "anticoagulant_medication": context.anticoagulant_medication,
                "inr_value": context.inr_value,
                "last_inr_date": context.last_inr_date,
                "is_smoker": context.is_smoker,
                "smoking_frequency": context.smoking_frequency,
                "alcohol_consumption": context.alcohol_consumption,
                "bruxism": context.bruxism,
                "adverse_reactions_to_anesthesia": context.adverse_reactions_to_anesthesia,
                "anesthesia_reaction_details": context.anesthesia_reaction_details,
                "last_updated_at": context.last_updated_at,
                "last_updated_by": context.last_updated_by,
            }
        return {
            "allergies": allergies,
            "medications": medications,
            "systemic_diseases": diseases,
            "surgical_history": surgeries,
            "version": await PatientsClinicalService._medical_history_version(
                db, clinic_id, patient_id
            ),
            **ctx,
        }

    @staticmethod
    async def compute_alerts(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> list[dict]:
        """Compute active alerts from normalized clinical rows.

        ``title`` is a Spanish fallback label (kept for API clients that
        print it). The UI builds the label from ``type`` + ``params`` in
        the user's language, so add any new value a label needs to
        ``params`` (#1676).
        """
        context = await PatientsClinicalService.get_medical_context(db, clinic_id, patient_id)
        allergies = await PatientsClinicalService.list_allergies(db, clinic_id, patient_id)
        diseases = await PatientsClinicalService.list_systemic_diseases(db, clinic_id, patient_id)

        alerts: list[dict] = []

        for allergy in allergies:
            if allergy.severity in ("high", "critical"):
                alerts.append(
                    {
                        "type": "allergy",
                        "severity": allergy.severity,
                        "title": f"Alergia: {allergy.name}",
                        "details": allergy.reaction,
                        "params": {"name": allergy.name},
                    }
                )

        if context is None:
            return alerts

        if context.is_pregnant:
            week = context.pregnancy_week
            alerts.append(
                {
                    "type": "pregnancy",
                    "severity": "high",
                    "title": f"Embarazada{f' ({week} semanas)' if week else ''}",
                    "details": None,
                    "params": {"week": week},
                }
            )

        if context.is_lactating:
            alerts.append(
                {
                    "type": "lactating",
                    "severity": "medium",
                    "title": "En período de lactancia",
                    "details": None,
                    "params": {},
                }
            )

        if context.is_on_anticoagulants:
            med = context.anticoagulant_medication
            inr = context.inr_value
            alerts.append(
                {
                    "type": "anticoagulant",
                    "severity": "critical",
                    "title": f"Anticoagulantes{f': {med}' if med else ''}",
                    "details": f"INR: {inr}" if inr else None,
                    "params": {"medication": med, "inr": inr},
                }
            )

        if context.adverse_reactions_to_anesthesia:
            alerts.append(
                {
                    "type": "anesthesia_reaction",
                    "severity": "critical",
                    "title": "Reacción adversa a anestesia",
                    "details": context.anesthesia_reaction_details,
                    "params": {},
                }
            )

        for disease in diseases:
            if disease.is_critical:
                alerts.append(
                    {
                        "type": "systemic_disease",
                        "severity": "high",
                        "title": disease.name,
                        "details": disease.notes,
                        "params": {"name": disease.name},
                    }
                )

        return alerts

    # --- Bulk medical-history upsert -----------------------------------

    @staticmethod
    async def replace_medical_history(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        payload: dict,
        user_id: UUID | None,
    ) -> None:
        """Replace allergies/medications/diseases/surgeries and context atomically.

        The frontend form submits the whole block, mirroring the old
        JSONB shape. Superseded rows are archived (never hard-deleted, so
        the clinical history survives every save) and the submitted set is
        inserted fresh, so the result stays deterministic.

        ``payload["version"]`` is the version the caller edited: when the
        stored history has moved on, the save would archive rows the caller
        never saw, so it raises :class:`StaleMedicalHistoryError`. Callers
        that send no version keep the old last-write-wins behaviour.
        """
        # One bulk save at a time per patient, so the check below holds.
        await db.execute(
            select(Patient.id)
            .where(Patient.id == patient_id, Patient.clinic_id == clinic_id)
            .with_for_update()
        )
        version = payload.get("version")
        if version is not None and version != (
            await PatientsClinicalService._medical_history_version(db, clinic_id, patient_id)
        ):
            raise StaleMedicalHistoryError

        for table_cls, key in (
            (Allergy, "allergies"),
            (Medication, "medications"),
            (SystemicDisease, "systemic_diseases"),
            (SurgicalHistory, "surgical_history"),
        ):
            existing = await db.execute(
                select(table_cls).where(
                    table_cls.clinic_id == clinic_id, table_cls.patient_id == patient_id
                )
            )
            for row in existing.scalars():
                row.status = "archived"

        for row in payload.get("allergies", []):
            db.add(Allergy(clinic_id=clinic_id, patient_id=patient_id, **row))
        for row in payload.get("medications", []):
            db.add(Medication(clinic_id=clinic_id, patient_id=patient_id, **row))
        for row in payload.get("systemic_diseases", []):
            db.add(SystemicDisease(clinic_id=clinic_id, patient_id=patient_id, **row))
        for row in payload.get("surgical_history", []):
            db.add(SurgicalHistory(clinic_id=clinic_id, patient_id=patient_id, **row))

        context_fields = {
            k: payload[k]
            for k in (
                "is_pregnant",
                "pregnancy_week",
                "is_lactating",
                "is_on_anticoagulants",
                "anticoagulant_medication",
                "inr_value",
                "last_inr_date",
                "is_smoker",
                "smoking_frequency",
                "alcohol_consumption",
                "bruxism",
                "adverse_reactions_to_anesthesia",
                "anesthesia_reaction_details",
            )
            if k in payload
        }
        await PatientsClinicalService.upsert_medical_context(
            db, clinic_id, patient_id, context_fields, user_id
        )
        await db.flush()
