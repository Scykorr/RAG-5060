from apps.api.services.citation_format import build_citation_entry, format_citation_label, retrieved_top5, verify_quote


def test_verify_quote_true_false():
    src = "Гринев прибыл в Белогорскую крепость и познакомился с Машей."
    assert verify_quote("Белогорскую крепость", src) is True
    assert verify_quote("совершенно другой текст", src) is False


def test_build_entry_verified():
    e = build_citation_entry(
        document="classic_Pushkin.txt",
        section="Глава I",
        quote="Белогорскую крепость",
        source_text="Гринев прибыл в Белогорскую крепость.",
        chunk_id="c1",
    )
    assert e["quote_verified"] is True
    assert "Документ:" in e["label"]
    assert "Раздел: Глава I" in e["label"]


def test_missing_section_ok():
    e = build_citation_entry(
        document="doc.txt",
        section=None,
        quote="нет в источнике такой фразы вообще",
        source_text="короткий текст",
        chunk_id="c2",
    )
    assert e["section"] == ""
    assert e["quote_verified"] is False
    assert "⚠" in e["label"]


def test_retrieved_order():
    class C:
        def __init__(self, i, text):
            self.id = f"id{i}"
            self.text = text
            self.version_id = "v"
            self.document_id = "d"
            self.metadata_json = {}

    chunks = [C(1, "a" * 10), C(2, "b" * 10), C(3, "c" * 10)]
    rows = retrieved_top5(chunks, name_by_ver={"v": "file.txt"}, stage="packed")
    assert [r["rank"] for r in rows] == [1, 2, 3]
    assert rows[0]["chunk_id"] == "id1"
    assert rows[0]["stage"] == "packed"


def test_format_label():
    s = format_citation_label(document="A", section=None, quote="hello world quote here", quote_verified=True)
    assert s.startswith("[Документ: A")
