"""Tests for the photo-aware media endpoints (issue #55)."""

from __future__ import annotations

import io
from uuid import uuid4

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.media import thumbnails
from app.modules.patients.models import Patient


def _png_bytes(size: tuple[int, int] = (512, 512)) -> bytes:
    """Render a tiny solid-color PNG so Pillow can decode + thumbnail it."""
    buf = io.BytesIO()
    Image.new("RGB", size, color=(255, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
async def photo_setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]

    clinic = Clinic(
        id=uuid4(),
        name="Photo Clinic",
        tax_id="B11111111",
        address={"street": "Foto St"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(clinic)
    await db_session.flush()

    db_session.add(ClinicMembership(id=uuid4(), user_id=user_id, clinic_id=clinic.id, role="admin"))
    patient = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Photo",
        last_name="Tester",
        phone="+34666112233",
    )
    db_session.add(patient)
    await db_session.commit()
    return {"clinic_id": str(clinic.id), "patient_id": str(patient.id)}


async def _upload_photo(
    client: AsyncClient,
    auth_headers: dict[str, str],
    patient_id: str,
    *,
    title: str = "intraoral",
    media_kind: str = "photo",
    media_category: str = "intraoral",
    media_subtype: str = "frontal",
) -> dict:
    response = await client.post(
        f"/api/v1/media/patients/{patient_id}/photos",
        headers=auth_headers,
        files={"file": (f"{title}.png", _png_bytes(), "image/png")},
        data={
            "title": title,
            "media_kind": media_kind,
            "media_category": media_category,
            "media_subtype": media_subtype,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


@pytest.mark.asyncio
async def test_upload_photo_classifies_and_returns_thumb_url(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    photo = await _upload_photo(client, auth_headers, photo_setup["patient_id"])
    assert photo["media_kind"] == "photo"
    assert photo["media_category"] == "intraoral"
    assert photo["media_subtype"] == "frontal"
    # URLs are present for thumbnailable images
    assert photo["thumb_url"], photo
    assert photo["medium_url"]
    assert photo["full_url"]


@pytest.mark.asyncio
async def test_invalid_subtype_rejected(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    response = await client.post(
        f"/api/v1/media/patients/{photo_setup['patient_id']}/photos",
        headers=auth_headers,
        files={"file": ("bad.png", _png_bytes(), "image/png")},
        data={
            "title": "bad",
            "media_kind": "photo",
            "media_category": "intraoral",
            "media_subtype": "panoramic",  # belongs to xray, not intraoral
        },
    )
    assert response.status_code == 400
    body = response.json()
    assert "Invalid media_subtype" in body.get("detail", body.get("message", ""))


@pytest.mark.asyncio
async def test_xray_kind_requires_xray_category(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    response = await client.post(
        f"/api/v1/media/patients/{photo_setup['patient_id']}/photos",
        headers=auth_headers,
        files={"file": ("rx.png", _png_bytes(), "image/png")},
        data={
            "title": "rx",
            "media_kind": "xray",
            "media_category": "intraoral",  # invalid combo
            "media_subtype": "panoramic",
        },
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_gallery_filters_by_category(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    patient_id = photo_setup["patient_id"]
    await _upload_photo(
        client,
        auth_headers,
        patient_id,
        title="intra",
        media_category="intraoral",
        media_subtype="frontal",
    )
    await _upload_photo(
        client,
        auth_headers,
        patient_id,
        title="extra",
        media_category="extraoral",
        media_subtype="smile",
    )

    listed = await client.get(
        f"/api/v1/media/patients/{patient_id}/photos?media_category=intraoral",
        headers=auth_headers,
    )
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 1
    assert body["data"][0]["media_category"] == "intraoral"


@pytest.mark.asyncio
async def test_pair_documents_same_patient(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    patient_id = photo_setup["patient_id"]
    a = await _upload_photo(
        client,
        auth_headers,
        patient_id,
        title="before",
        media_category="clinical",
        media_subtype="before",
    )
    b = await _upload_photo(
        client,
        auth_headers,
        patient_id,
        title="after",
        media_category="clinical",
        media_subtype="after",
    )

    response = await client.post(
        f"/api/v1/media/documents/{a['id']}/pair/{b['id']}",
        headers=auth_headers,
    )
    assert response.status_code == 200
    paired = response.json()["data"]
    assert paired["paired_document_id"] == b["id"]


@pytest.mark.asyncio
async def test_pair_rejects_cross_patient(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict[str, str],
    photo_setup: dict,
) -> None:
    patient_id = photo_setup["patient_id"]
    a = await _upload_photo(client, auth_headers, patient_id, title="a")

    other_patient = Patient(
        id=uuid4(),
        clinic_id=photo_setup["clinic_id"],
        first_name="Other",
        last_name="Patient",
    )
    db_session.add(other_patient)
    await db_session.commit()

    b = await _upload_photo(
        client,
        auth_headers,
        str(other_patient.id),
        title="b",
    )

    response = await client.post(
        f"/api/v1/media/documents/{a['id']}/pair/{b['id']}",
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_unpair_clears_both_sides(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    patient_id = photo_setup["patient_id"]
    a = await _upload_photo(client, auth_headers, patient_id, title="a")
    b = await _upload_photo(client, auth_headers, patient_id, title="b")

    await client.post(f"/api/v1/media/documents/{a['id']}/pair/{b['id']}", headers=auth_headers)
    response = await client.delete(f"/api/v1/media/documents/{a['id']}/pair", headers=auth_headers)
    assert response.status_code == 200

    fetched_b = await client.get(f"/api/v1/media/documents/{b['id']}", headers=auth_headers)
    assert fetched_b.json()["data"]["paired_document_id"] is None


@pytest.mark.asyncio
async def test_patch_photo_metadata(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    photo = await _upload_photo(
        client,
        auth_headers,
        photo_setup["patient_id"],
        media_category="clinical",
        media_subtype="reference",
    )
    response = await client.patch(
        f"/api/v1/media/documents/{photo['id']}/photo-metadata",
        headers=auth_headers,
        json={"media_subtype": "before", "tags": ["composite", "tooth-26"]},
    )
    assert response.status_code == 200
    updated = response.json()["data"]
    assert updated["media_subtype"] == "before"
    assert updated["tags"] == ["composite", "tooth-26"]


@pytest.mark.asyncio
async def test_repairing_photo_clears_previous_partners(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    patient_id = photo_setup["patient_id"]
    a = await _upload_photo(client, auth_headers, patient_id, title="a")
    b = await _upload_photo(client, auth_headers, patient_id, title="b")
    c = await _upload_photo(client, auth_headers, patient_id, title="c")
    d = await _upload_photo(client, auth_headers, patient_id, title="d")

    r1 = await client.post(
        f"/api/v1/media/documents/{a['id']}/pair/{b['id']}", headers=auth_headers
    )
    assert r1.status_code == 200
    r2 = await client.post(
        f"/api/v1/media/documents/{c['id']}/pair/{d['id']}", headers=auth_headers
    )
    assert r2.status_code == 200

    # Re-pair A with C: both B and D must lose their stale links to A and C.
    r3 = await client.post(
        f"/api/v1/media/documents/{a['id']}/pair/{c['id']}", headers=auth_headers
    )
    assert r3.status_code == 200

    fetched_a = (
        await client.get(f"/api/v1/media/documents/{a['id']}", headers=auth_headers)
    ).json()["data"]
    fetched_b = (
        await client.get(f"/api/v1/media/documents/{b['id']}", headers=auth_headers)
    ).json()["data"]
    fetched_c = (
        await client.get(f"/api/v1/media/documents/{c['id']}", headers=auth_headers)
    ).json()["data"]
    fetched_d = (
        await client.get(f"/api/v1/media/documents/{d['id']}", headers=auth_headers)
    ).json()["data"]
    assert fetched_a["paired_document_id"] == c["id"]
    assert fetched_c["paired_document_id"] == a["id"]
    assert fetched_b["paired_document_id"] is None
    assert fetched_d["paired_document_id"] is None


@pytest.mark.asyncio
async def test_patch_metadata_and_upload_pair_clear_previous_partner(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    patient_id = photo_setup["patient_id"]
    a = await _upload_photo(client, auth_headers, patient_id, title="a")
    b = await _upload_photo(client, auth_headers, patient_id, title="b")
    c = await _upload_photo(client, auth_headers, patient_id, title="c")

    await client.post(f"/api/v1/media/documents/{a['id']}/pair/{b['id']}", headers=auth_headers)

    # Re-pair A -> C via PATCH photo-metadata: B must be unpaired.
    patch_res = await client.patch(
        f"/api/v1/media/documents/{a['id']}/photo-metadata",
        headers=auth_headers,
        json={"paired_document_id": c["id"]},
    )
    assert patch_res.status_code == 200
    fetched_b = (
        await client.get(f"/api/v1/media/documents/{b['id']}", headers=auth_headers)
    ).json()["data"]
    assert fetched_b["paired_document_id"] is None

    # Upload D paired to C: A must be unpaired from C.
    upload_res = await client.post(
        f"/api/v1/media/patients/{patient_id}/photos",
        headers=auth_headers,
        files={"file": ("d.png", _png_bytes(), "image/png")},
        data={
            "title": "d",
            "media_kind": "photo",
            "media_category": "intraoral",
            "media_subtype": "frontal",
            "paired_document_id": c["id"],
        },
    )
    assert upload_res.status_code == 201, upload_res.text
    fetched_a = (
        await client.get(f"/api/v1/media/documents/{a['id']}", headers=auth_headers)
    ).json()["data"]
    assert fetched_a["paired_document_id"] is None


@pytest.mark.asyncio
async def test_deleting_paired_photo_clears_surviving_partner(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    patient_id = photo_setup["patient_id"]
    a = await _upload_photo(client, auth_headers, patient_id, title="a")
    b = await _upload_photo(client, auth_headers, patient_id, title="b")

    await client.post(f"/api/v1/media/documents/{a['id']}/pair/{b['id']}", headers=auth_headers)

    deleted = await client.delete(f"/api/v1/media/documents/{a['id']}", headers=auth_headers)
    assert deleted.status_code == 204

    fetched_b = (
        await client.get(f"/api/v1/media/documents/{b['id']}", headers=auth_headers)
    ).json()["data"]
    assert fetched_b["paired_document_id"] is None

    paired_list = await client.get(
        f"/api/v1/media/patients/{patient_id}/photos",
        params={"pair_status": "paired"},
        headers=auth_headers,
    )
    assert paired_list.status_code == 200
    assert paired_list.json()["data"] == []


@pytest.mark.asyncio
async def test_deleted_photo_cannot_be_paired_or_edited(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    """#1431: a deleted photo answers 404 to pair / PUT / PATCH, like the gallery."""
    patient_id = photo_setup["patient_id"]
    gone = await _upload_photo(client, auth_headers, patient_id, title="gone")
    live = await _upload_photo(client, auth_headers, patient_id, title="live")

    deleted = await client.delete(f"/api/v1/media/documents/{gone['id']}", headers=auth_headers)
    assert deleted.status_code == 204

    pair = await client.post(
        f"/api/v1/media/documents/{live['id']}/pair/{gone['id']}", headers=auth_headers
    )
    assert pair.status_code == 404, pair.text
    pair_reverse = await client.post(
        f"/api/v1/media/documents/{gone['id']}/pair/{live['id']}", headers=auth_headers
    )
    assert pair_reverse.status_code == 404, pair_reverse.text

    patch_target = await client.patch(
        f"/api/v1/media/documents/{live['id']}/photo-metadata",
        json={"paired_document_id": gone["id"]},
        headers=auth_headers,
    )
    assert patch_target.status_code == 404, patch_target.text

    upload_paired = await client.post(
        f"/api/v1/media/patients/{patient_id}/photos",
        headers=auth_headers,
        files={"file": ("new.png", _png_bytes(), "image/png")},
        data={
            "title": "new",
            "media_kind": "photo",
            "media_category": "intraoral",
            "media_subtype": "frontal",
            "paired_document_id": gone["id"],
        },
    )
    assert upload_paired.status_code == 404, upload_paired.text

    patch_deleted = await client.patch(
        f"/api/v1/media/documents/{gone['id']}/photo-metadata",
        json={"tags": ["x"]},
        headers=auth_headers,
    )
    assert patch_deleted.status_code == 404, patch_deleted.text

    put_deleted = await client.put(
        f"/api/v1/media/documents/{gone['id']}",
        json={"title": "renamed"},
        headers=auth_headers,
    )
    assert put_deleted.status_code == 404, put_deleted.text

    fetched_live = (
        await client.get(f"/api/v1/media/documents/{live['id']}", headers=auth_headers)
    ).json()["data"]
    assert fetched_live["paired_document_id"] is None


@pytest.mark.asyncio
async def test_patch_self_pair_is_400(
    client: AsyncClient, auth_headers: dict[str, str], photo_setup: dict
) -> None:
    """#1431: pairing a photo with itself via PATCH is a 400, like POST /pair."""
    photo = await _upload_photo(client, auth_headers, photo_setup["patient_id"], title="self")
    response = await client.patch(
        f"/api/v1/media/documents/{photo['id']}/photo-metadata",
        json={"paired_document_id": photo["id"]},
        headers=auth_headers,
    )
    assert response.status_code == 400, response.text


def test_thumbnail_skips_images_over_the_pixel_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(thumbnails, "MAX_PIXELS", 1_000_000)

    assert thumbnails._render(_png_bytes((1000, 1000)), thumbnails.THUMB_SIZE, 80) is not None
    assert thumbnails._render(_png_bytes((1001, 1000)), thumbnails.THUMB_SIZE, 80) is None


def test_thumbnail_reads_a_large_jpeg_at_a_smaller_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(thumbnails, "MAX_PIXELS", 1_000_000)
    buf = io.BytesIO()
    Image.new("RGB", (4000, 3000), color=(255, 0, 0)).save(buf, format="JPEG")

    rendered = thumbnails._render(buf.getvalue(), thumbnails.THUMB_SIZE, 80)

    assert rendered is not None
    with Image.open(io.BytesIO(rendered)) as img:
        assert img.size == (256, 192)
