"""B3: author aliases load from configs/author_aliases.json (classic_* preserved)."""

from __future__ import annotations

from apps.api.services import author_catalog as ac
from apps.api.services import query_intent as qi
from apps.api.services import text_normalize as tn


def test_aliases_loaded_from_config():
    ac.load_author_catalog(force=True)
    qi.reload_author_dicts()
    assert qi.AUTHOR_ALIASES.get("пушкин") == "Pushkin"
    assert qi.AUTHOR_ALIASES.get("чехова") == "Chekhov"
    assert "Chekhov" in qi.AUTHOR_FILENAME_TOKENS
    assert "chehov" in qi.AUTHOR_FILENAME_TOKENS["Chekhov"]


def test_detect_author_classic_surfaces():
    qi.reload_author_dicts()
    ru, key = qi.detect_author("Сколько произведений Чехова в базе?")
    assert key == "Chekhov"
    assert ru and "чехов" in ru
    ru2, key2 = qi.detect_author("что сказать о творчестве Пушкина?")
    assert key2 == "Pushkin"


def test_text_banner_uses_catalog():
    ac.load_author_catalog(force=True)
    key = tn.author_key_from_text("Автор: Лев Толстой\n\nТекст.")
    assert key == "Tolstoy"


def test_no_hardcoded_alias_block_in_query_intent_source():
    # AUTHOR_ALIASES must be populated from JSON, not a giant literal in source.
    import inspect
    from pathlib import Path

    src = Path(inspect.getsourcefile(qi)).read_text(encoding="utf-8")
    assert "configs/author_aliases.json" in src or "author_catalog" in src
    assert '"пушкин": "Pushkin"' not in src
