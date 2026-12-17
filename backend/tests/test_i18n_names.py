"""Shared catalog-name resolver — priority chain + any-non-empty fallback."""

from app.core.i18n_names import CATALOG_NAME_PRIORITY, catalog_name


def test_prefers_priority_order():
    names = {"en": "Filling", "es": "Empaste", "ar": "حشوة"}
    assert catalog_name(names) == "Empaste"


def test_arabic_only_item_resolves():
    # Items created under a core-only locale must not degrade to None.
    assert catalog_name({"ar": "تبييض الأسنان"}) == "تبييض الأسنان"


def test_arabic_beats_catchall_when_present():
    names = {"de": "Bleaching", "ar": "تبييض"}
    assert catalog_name(names) == "Bleaching"
    names2 = {"nl": "Bleken", "ar": "تبييض"}
    # 'ar' is in the priority chain; 'nl' only via catch-all
    assert catalog_name(names2) == "تبييض"


def test_empty_strings_skipped():
    assert catalog_name({"es": "", "en": "  ", "fr": "Détartrage"}) == "Détartrage"
    assert catalog_name({"es": "", "en": ""}) is None


def test_none_and_non_dict_inputs():
    assert catalog_name(None) is None
    assert catalog_name({}) is None
    assert catalog_name("not-a-dict") is None


def test_priority_chain_covers_known_locales():
    """CATALOG_NAME_PRIORITY must list the core locales; future locales
    are added by appending to the tuple — this test pins the known set
    without breaking when a new locale is added."""
    for lang in ("es", "en", "fr", "pt", "ta", "te", "hi", "de", "hu", "it", "pl"):
        assert lang in CATALOG_NAME_PRIORITY, f"{lang} missing from CATALOG_NAME_PRIORITY"


def test_message_locale_wins_over_priority_order():
    # A patient-facing message in English names the item in English (#1209).
    names = {"es": "Empaste", "en": "Filling", "fr": "Obturation"}
    assert catalog_name(names, "en") == "Filling"
    assert catalog_name(names, "fr") == "Obturation"
    assert catalog_name(names, "es") == "Empaste"


def test_regional_locale_uses_its_base_language():
    names = {"es": "Corona", "pt": "Coroa"}
    assert catalog_name(names, "pt-BR") == "Coroa"
    assert catalog_name({"es": "Corona", "zh-CN": "牙冠"}, "zh-CN") == "牙冠"


def test_locale_without_translation_falls_back_to_priority_order():
    names = {"en": "Filling", "es": "Empaste"}
    assert catalog_name(names, "de") == "Empaste"
    assert catalog_name({"es": "", "en": "Filling"}, "es") == "Filling"
    assert catalog_name({"es": "Empaste", "en": "  "}, "en") == "Empaste"


def test_no_locale_keeps_the_previous_order():
    names = {"en": "Filling", "es": "Empaste"}
    assert catalog_name(names, None) == "Empaste"
    assert catalog_name(names, "") == "Empaste"
    assert catalog_name(None, "en") is None
