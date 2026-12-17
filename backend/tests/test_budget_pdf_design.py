"""Quote PDF layout: real Latin font, optional columns, escaped text."""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace as N

from app.modules.budget.pdf import BudgetPDFService


def _item(name="Synthetic filling", tooth=None, surfaces=None, discount="0", notes=None):
    amount = Decimal("80")
    return N(
        catalog_item=N(names={"en": name}),
        tooth_number=tooth,
        surfaces=surfaces,
        notes=notes,
        quantity=1,
        unit_price=amount,
        line_subtotal=amount,
        line_discount=Decimal(discount),
        line_total=amount - Decimal(discount),
        vat_rate=Decimal("0"),
    )


def _html(items, clinic=None, **budget_overrides):
    total = sum((i.line_total for i in items), Decimal("0"))
    budget = N(
        budget_number="PDF-SYNTH-002",
        version=1,
        status="sent",
        created_at=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
        valid_from=date(2026, 10, 1),
        valid_until=date(2026, 10, 31),
        global_discount_type=None,
        global_discount_value=None,
        items=items,
        patient=N(first_name="Synthetic", last_name="Patient"),
        assigned_professional=None,
        subtotal=total,
        total=total,
        total_tax=Decimal("0"),
        total_discount=Decimal("0"),
        patient_notes=None,
    )
    for key, value in budget_overrides.items():
        setattr(budget, key, value)
    clinic = clinic or N(
        name="Synthetic Clinic",
        timezone="UTC",
        currency="EUR",
        address={
            "street": "1 Test Street",
            "postal_code": "00000",
            "city": "Testville",
            "country": "XX",
        },
        phone=None,
        email=None,
    )
    return BudgetPDFService._generate_html(budget, clinic, False, "en", None)


def test_noto_sans_comes_before_the_cjk_face():
    """The image has Noto Sans but neither Helvetica nor Arial: listing the
    CJK face first rendered Latin text in its Latin glyphs, without bold."""
    html = _html([_item()])
    stack = html.split("font-family:", 1)[1].split(";", 1)[0]
    assert stack.index("'Noto Sans'") < stack.index("'Noto Sans CJK SC'")


def test_discount_and_tooth_columns_only_when_used():
    plain = _html([_item()])
    assert ">Discount<" not in plain
    assert ">Tooth<" not in plain

    detailed = _html([_item(tooth=46, surfaces=["O", "D"], discount="10")])
    assert ">Discount<" in detailed
    assert ">Tooth<" in detailed
    assert "O, D" in detailed


def test_subtotal_only_when_something_sits_between_it_and_the_total():
    assert "Subtotal" not in _html([_item()])
    assert "Subtotal" in _html([_item()], total_discount=Decimal("5"))


def test_clinic_tax_id_and_legal_name_in_header_and_no_country_code():
    clinic = N(
        name="Synthetic Clinic",
        legal_name="Synthetic Clinic Ltd",
        tax_id="X0000000",
        timezone="UTC",
        currency="EUR",
        address={"street": "1 Test Street", "city": "Testville", "country": "XX"},
        phone="000",
        email="clinic@example.test",
    )
    html = _html([_item()], clinic=clinic)
    assert "Synthetic Clinic Ltd" in html
    assert "Tax ID X0000000" in html
    assert "Testville" in html
    assert ", XX" not in html


def test_user_text_is_escaped():
    html = _html(
        [_item(name="<b>Crown</b>", notes="a < b")],
        patient_notes="<script>x</script>",
    )
    assert "<b>Crown</b>" not in html
    assert "&lt;b&gt;Crown&lt;/b&gt;" in html
    assert "a &lt; b" in html
    assert "<script>" not in html


def test_footer_carries_the_page_counter():
    html = _html([_item()])
    assert "counter(page)" in html
    assert "counter(pages)" in html


def _clinic_with_letterhead(letterhead):
    return N(
        name="Synthetic Clinic",
        tax_id="X0000000",
        timezone="UTC",
        currency="EUR",
        address={"street": "1 Test Street", "city": "Testville"},
        phone="000",
        email="clinic@example.test",
        settings={"documents": {"letterhead": letterhead}},
    )


def test_letterhead_overrides_and_logo():
    html = _html(
        [_item()],
        clinic=_clinic_with_letterhead(
            {
                "name": "Letterhead Name",
                "phone": "111",
                "logo": "data:image/png;base64,AAAA",
            }
        ),
    )
    assert "Letterhead Name" in html
    assert "111" in html
    assert "clinic@example.test" in html  # not overridden: profile value
    assert "1 Test Street" in html
    assert 'src="data:image/png;base64,AAAA"' in html


def test_letterhead_logo_must_be_inline():
    html = _html(
        [_item()],
        clinic=_clinic_with_letterhead({"logo": "http://example.test/logo.png"}),
    )
    assert "example.test/logo.png" not in html
