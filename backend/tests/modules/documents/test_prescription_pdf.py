"""A prescription's per-medication notes print on its PDF (#1425)."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from app.modules.documents.pdf import DocumentPDFService


@pytest.mark.asyncio
async def test_prescription_pdf_prints_each_medication_notes(
    client, auth_headers, test_patient
) -> None:
    if not shutil.which("pdftotext"):
        pytest.skip("poppler pdftotext is not installed")
    response = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "document_type": "prescription",
            "title": "Rx",
            "content": {
                "diagnosis": "Pericoronitis",
                "medications": [
                    {
                        "name": "Amoxicillin",
                        "dose": "500 mg",
                        "frequency": "every 8 h",
                        "duration": "7 days",
                        "notes": "Take with food <b>stop</b> if rash",
                    },
                    {"name": "Ibuprofen", "dose": "600 mg"},
                ],
            },
        },
    )
    assert response.status_code == 201, response.text
    doc_id = response.json()["data"]["id"]

    response = await client.post(
        "/api/v1/documents/generate?locale=en",
        headers=auth_headers,
        json={"document_id": doc_id},
    )
    assert response.status_code == 200, response.text
    response = await client.get(f"/api/v1/documents/{doc_id}/download", headers=auth_headers)
    assert response.status_code == 200

    text = subprocess.run(
        ["pdftotext", "-", "-"], input=response.content, capture_output=True, check=True
    ).stdout.decode()
    flat = " ".join(text.split())
    assert "Amoxicillin" in flat
    # Printed as typed: the markup is escaped text, not rendered HTML.
    assert "Take with food <b>stop</b> if rash" in flat
    assert "Ibuprofen" in flat


def test_medication_notes_are_html_escaped_and_optional() -> None:
    labels = {
        "medName": "Medication",
        "dose": "Dose",
        "frequency": "Frequency",
        "duration": "Duration",
        "diagnosis": "Diagnosis",
        "medications": "Medications",
        "notes": "Notes",
    }
    html = DocumentPDFService._render_body(
        "prescription",
        {
            "medications": [
                {"name": "A", "notes": '<script>x</script> & "q"'},
                {"name": "B", "notes": None},
                {"name": "C"},
            ]
        },
        labels,
        "en",
    )
    assert "<script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt; &amp; &quot;q&quot;" in html
    assert html.count('class="med-notes"') == 1
