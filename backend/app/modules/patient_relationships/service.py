"""PatientRelationshipsService — patient relationships CRUD.

Cross-module read of ``patients`` is allowed: this module lists ``patients``
in ``manifest.depends`` (ADR 0002).
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.patients.models import Patient

from .models import PatientRelationship
from .schemas import INVERSE_RELATIONSHIP_TYPE


class PatientRelationshipsService:
    # --- Relationships ------------------------------------------------------

    @staticmethod
    async def _assert_patient_in_clinic(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> None:
        stmt = select(Patient.id).where(Patient.id == patient_id, Patient.clinic_id == clinic_id)
        found = (await db.execute(stmt)).scalar_one_or_none()
        if found is None:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="related_patient_id does not match a patient in this clinic",
            )

    @staticmethod
    async def create_relationship(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, data: dict
    ) -> PatientRelationship:
        related_patient_id = data["related_patient_id"]
        # relationship_type validity is enforced by the schema's Literal
        # (422 on bad input), matching how the rest of the repo validates.
        relationship_type = data["relationship_type"]

        if related_patient_id == patient_id:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="A patient cannot be related to themselves",
            )
        await PatientRelationshipsService._assert_patient_in_clinic(
            db, clinic_id, related_patient_id
        )

        # A pair can only be linked once, in either direction. The unique key
        # covers one direction only, so serialise on the two patient rows
        # (in id order, so A→B and B→A can't deadlock) before the check.
        await db.execute(
            select(Patient.id)
            .where(
                Patient.clinic_id == clinic_id,
                Patient.id.in_([patient_id, related_patient_id]),
            )
            .order_by(Patient.id)
            .with_for_update()
        )
        existing_stmt = select(PatientRelationship.id).where(
            PatientRelationship.clinic_id == clinic_id,
            or_(
                (PatientRelationship.patient_id == patient_id)
                & (PatientRelationship.related_patient_id == related_patient_id),
                (PatientRelationship.patient_id == related_patient_id)
                & (PatientRelationship.related_patient_id == patient_id),
            ),
        )
        if (await db.execute(existing_stmt)).scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=http_status.HTTP_409_CONFLICT,
                detail="These two patients are already linked",
            )

        row = PatientRelationship(
            clinic_id=clinic_id,
            patient_id=patient_id,
            related_patient_id=related_patient_id,
            relationship_type=relationship_type,
            notes=data.get("notes"),
        )
        db.add(row)
        return row

    @staticmethod
    async def get_relationship(
        db: AsyncSession, clinic_id: UUID, relationship_id: UUID
    ) -> PatientRelationship | None:
        stmt = select(PatientRelationship).where(
            PatientRelationship.id == relationship_id, PatientRelationship.clinic_id == clinic_id
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def update_relationship(
        db: AsyncSession, row: PatientRelationship, data: dict
    ) -> PatientRelationship:
        # data is already model_dump(exclude_unset=True) from the router,
        # so every key here was explicitly sent by the client -- including
        # an explicit `null`, which is how a client clears an optional
        # field like `notes`. Don't re-filter on `is not None` here: that
        # would silently turn "clear this field" into a no-op.
        for key, value in data.items():
            setattr(row, key, value)
        return row

    @staticmethod
    async def delete_relationship(db: AsyncSession, row: PatientRelationship) -> None:
        await db.delete(row)

    @staticmethod
    async def list_relationships_for_patient(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> list[dict]:
        """Both directions: rows where patient is the subject, and rows
        where patient is the *related* party (flipped to the inverse
        label so the list always reads "this person is my ___")."""
        stmt = select(PatientRelationship).where(
            PatientRelationship.clinic_id == clinic_id,
            or_(
                PatientRelationship.patient_id == patient_id,
                PatientRelationship.related_patient_id == patient_id,
            ),
        )
        rows = (await db.execute(stmt)).scalars().all()
        if not rows:
            return []

        other_ids = {
            (r.related_patient_id if r.patient_id == patient_id else r.patient_id) for r in rows
        }
        others = (
            (
                await db.execute(
                    select(Patient).where(Patient.id.in_(other_ids), Patient.clinic_id == clinic_id)
                )
            )
            .scalars()
            .all()
        )
        names = {p.id: p.full_name for p in others}

        results = []
        for r in rows:
            if r.patient_id == patient_id:
                other_id = r.related_patient_id
                label = r.relationship_type
            else:
                other_id = r.patient_id
                label = INVERSE_RELATIONSHIP_TYPE.get(r.relationship_type, r.relationship_type)
            results.append(
                {
                    "id": r.id,
                    "patient_id": patient_id,
                    "related_patient_id": other_id,
                    "related_patient_name": names.get(other_id, "—"),
                    "relationship_type": label,
                    "notes": r.notes,
                    "created_at": r.created_at,
                }
            )
        return results

    @staticmethod
    async def create_family_relationships(
        db: AsyncSession,
        clinic_id: UUID,
        *,
        child_ids: list[UUID],
        parent_patient_id: UUID | None = None,
        link_siblings: bool = True,
        excluded_sibling_ids: list[UUID] | None = None,
        notes: dict[UUID, str] | None = None,
    ) -> dict:
        """Create missing sibling-sibling and child-parent links atomically.

        Reuses the ordered patient row lock (#870) and bidirectional pair
        exclusivity of :meth:`create_relationship`, treating already-existing
        pairs as ``existing`` instead of raising 409.
        """
        ordered_children = list(dict.fromkeys(child_ids))
        excluded_set = set(excluded_sibling_ids or [])
        notes_map = {k: v.strip() for k, v in (notes or {}).items() if v and v.strip()}

        candidate_patient_ids = set(ordered_children)
        if parent_patient_id is not None:
            candidate_patient_ids.add(parent_patient_id)

        # Lock all valid clinic patients in deterministic ID order (#870)
        valid_ids = set(
            (
                await db.execute(
                    select(Patient.id)
                    .where(
                        Patient.clinic_id == clinic_id,
                        Patient.id.in_(candidate_patient_ids),
                        Patient.status != "archived",
                    )
                    .order_by(Patient.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )

        # Load all existing relationships between any pair in valid_ids (both directions)
        existing_pairs: set[frozenset[UUID]] = set()
        if valid_ids:
            existing_rows = (
                await db.execute(
                    select(
                        PatientRelationship.patient_id,
                        PatientRelationship.related_patient_id,
                    ).where(
                        PatientRelationship.clinic_id == clinic_id,
                        PatientRelationship.patient_id.in_(valid_ids),
                        PatientRelationship.related_patient_id.in_(valid_ids),
                    )
                )
            ).all()
            existing_pairs = {
                frozenset((r.patient_id, r.related_patient_id)) for r in existing_rows
            }

        created: list[dict] = []
        existing: list[dict] = []
        rejected: list[dict] = []

        # 1. Sibling-sibling pairs (all combinations among non-excluded children)
        if link_siblings:
            # The adult chosen as parent is never a sibling, even if she was ticked as a child by mistake.
            sibling_pool = [
                cid
                for cid in ordered_children
                if cid not in excluded_set and cid != parent_patient_id
            ]
            for i in range(len(sibling_pool)):
                for j in range(i + 1, len(sibling_pool)):
                    a, b = sibling_pool[i], sibling_pool[j]
                    if a not in valid_ids or b not in valid_ids:
                        rejected.append(
                            {
                                "patient_id": a,
                                "related_patient_id": b,
                                "relationship_type": "sibling",
                                "reason": "patient_not_found",
                            }
                        )
                        continue
                    pair_key = frozenset((a, b))
                    if pair_key in existing_pairs:
                        existing.append(
                            {
                                "patient_id": a,
                                "related_patient_id": b,
                                "relationship_type": "sibling",
                            }
                        )
                        continue
                    pair_note = notes_map.get(a) or notes_map.get(b)
                    db.add(
                        PatientRelationship(
                            clinic_id=clinic_id,
                            patient_id=a,
                            related_patient_id=b,
                            relationship_type="sibling",
                            notes=pair_note,
                        )
                    )
                    existing_pairs.add(pair_key)
                    created.append(
                        {
                            "patient_id": a,
                            "related_patient_id": b,
                            "relationship_type": "sibling",
                        }
                    )

        # 2. Child -> parent pairs: related_patient (adult) is patient's (child's) "parent"
        #    so the child's page shows "parent" and the adult's page flips to "child".
        if parent_patient_id is not None:
            parent_valid = parent_patient_id in valid_ids
            for cid in ordered_children:
                if cid == parent_patient_id:
                    rejected.append(
                        {
                            "patient_id": cid,
                            "related_patient_id": parent_patient_id,
                            "relationship_type": "parent",
                            "reason": "self_relationship",
                        }
                    )
                    continue
                if not parent_valid:
                    rejected.append(
                        {
                            "patient_id": cid,
                            "related_patient_id": parent_patient_id,
                            "relationship_type": "parent",
                            "reason": "parent_not_found",
                        }
                    )
                    continue
                if cid not in valid_ids:
                    rejected.append(
                        {
                            "patient_id": cid,
                            "related_patient_id": parent_patient_id,
                            "relationship_type": "parent",
                            "reason": "patient_not_found",
                        }
                    )
                    continue
                pair_key = frozenset((cid, parent_patient_id))
                if pair_key in existing_pairs:
                    existing.append(
                        {
                            "patient_id": cid,
                            "related_patient_id": parent_patient_id,
                            "relationship_type": "parent",
                        }
                    )
                    continue
                db.add(
                    PatientRelationship(
                        clinic_id=clinic_id,
                        patient_id=cid,
                        related_patient_id=parent_patient_id,
                        relationship_type="parent",
                        notes=notes_map.get(cid),
                    )
                )
                existing_pairs.add(pair_key)
                created.append(
                    {
                        "patient_id": cid,
                        "related_patient_id": parent_patient_id,
                        "relationship_type": "parent",
                    }
                )

        await db.flush()
        return {
            "created": created,
            "existing": existing,
            "rejected": rejected,
            "created_count": len(created),
            "existing_count": len(existing),
            "rejected_count": len(rejected),
        }
