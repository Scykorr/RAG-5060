#!/usr/bin/env python3
"""Fetch Russian classics from ru.wikisource.org into data/corpus/ru_classic/.

Designed for 100 docs now and 500+ later (same CSV schema).
Stdlib only (+ optional httpx if already installed).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = Path(__file__).resolve().parent / "manifest_ru_classic.csv"
API = "https://ru.wikisource.org/w/api.php"
UA = "RAG5060-corpus/1.0 (local offline RAG; contact: fedosov@local; +https://github.com/local)"
MIN_DELAY_SEC = 1.2
MAX_REPLACEMENTS = 10
ASSEMBLE_CHAPTER_RE = re.compile(r"(Глава|Эпилог|Часть\s+[IVXLC]+$)", re.I)

# Per-author fallback titles when primary page is missing.
FALLBACKS: dict[str, list[tuple[str, str, str, str]]] = {
    # title, wikisource_page, year, genre
    "Пушкин": [
        ("Руслан и Людмила", "Руслан и Людмила (Пушкин)", "1820", "поэма"),
        ("Домик в Коломне", "Домик в Коломне (Пушкин)", "1830", "поэма"),
        ("Сказка о золотом петушке", "Сказка о золотом петушке (Пушкин)", "1834", "сказка"),
    ],
    "Лермонтов": [
        ("Кавказский пленник", "Кавказский пленник (Лермонтов)", "1828", "поэма"),
        ("Аул Бастунджи", "Аул Бастунджи (Лермонтов)", "1831", "поэма"),
        ("Кинжал", "Кинжал (Лермонтов)", "1838", "лирика"),
    ],
    "Толстой": [
        ("Отец Сергий", "Отец Сергий (Толстой)", "1911", "повесть"),
        ("Крейцерова соната", "Крейцерова соната (Толстой)", "1889", "повесть"),
        ("Анна Каренина", "Анна Каренина (Толстой)", "1877", "роман"),
    ],
    "Гоголь": [
        ("Невский проспект", "Невский проспект (Гоголь)", "1835", "повесть"),
        ("Записки сумасшедшего", "Записки сумасшедшего (Гоголь)", "1835", "повесть"),
    ],
    "Чехов": [
        ("Ионыч", "Ионыч (Чехов)", "1898", "рассказ"),
        ("Палата № 6", "Палата № 6 (Чехов)", "1892", "повесть"),
        ("Крыжовник", "Крыжовник (Чехов)", "1898", "рассказ"),
    ],
    "Тургенев": [
        ("Муму", "Муму (Тургенев)", "1854", "рассказ"),
        ("Хорь и Калиныч", "Хорь и Калиныч (Тургенев)", "1847", "рассказ"),
    ],
    "Тютчев": [
        ("Фонтан", "Фонтан (Тютчев)", "1836", "лирика"),
        ("Есть в осени первоначальной", "Есть в осени первоначальной (Тютчев)", "1857", "лирика"),
    ],
    "Фет": [
        ("Вечер", "Вечер (Фет)", "1855", "лирика"),
        ("Сияла ночь луной был полон сад", "Сияла ночь. Луной был полон сад (Фет)", "1877", "лирика"),
    ],
}


def http_get(params: dict, timeout: int = 60) -> dict:
    q = urllib.parse.urlencode({**params, "format": "json"})
    url = f"{API}?{q}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    last_err: Exception | None = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_err = exc
            time.sleep(min(8.0, (1.5**attempt) * MIN_DELAY_SEC))
    raise RuntimeError(f"API failed after retries: {last_err}")


def slugify(author: str, title: str) -> str:
    raw = f"{author}_{title}".lower()
    table = str.maketrans(
        {
            "а": "a",
            "б": "b",
            "в": "v",
            "г": "g",
            "д": "d",
            "е": "e",
            "ё": "e",
            "ж": "zh",
            "з": "z",
            "и": "i",
            "й": "y",
            "к": "k",
            "л": "l",
            "м": "m",
            "н": "n",
            "о": "o",
            "п": "p",
            "р": "r",
            "с": "s",
            "т": "t",
            "у": "u",
            "ф": "f",
            "х": "h",
            "ц": "ts",
            "ч": "ch",
            "ш": "sh",
            "щ": "sch",
            "ъ": "",
            "ы": "y",
            "ь": "",
            "э": "e",
            "ю": "yu",
            "я": "ya",
            " ": "_",
            "-": "_",
            "—": "_",
            "–": "_",
            ",": "",
            ".": "",
            "!": "",
            "?": "",
            "«": "",
            "»": "",
            '"': "",
            "'": "",
            "(": "",
            ")": "",
            "№": "n",
            "/": "_",
        }
    )
    s = raw.translate(table)
    s = re.sub(r"[^a-z0-9_]+", "", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s[:120] or "work"


def modernize_orthography(text: str) -> str:
    """Best-effort pre-reform → modern Cyrillic (keeps meaning, not a full transliterator)."""
    text = text.replace("ѣ", "е").replace("Ѣ", "Е")
    text = text.replace("і", "и").replace("І", "И")
    text = text.replace("ѳ", "ф").replace("Ѳ", "Ф")
    text = text.replace("ѵ", "и").replace("Ѵ", "И")
    # trailing hard sign after consonants at word end
    text = re.sub(r"([бвгджзклмнпрстфхцчшщ])ъ(?=\s|[.,;:!?\"»]|$)", r"\1", text, flags=re.I)
    return text


def strip_templates(wikitext: str) -> str:
    out: list[str] = []
    i = 0
    n = len(wikitext)
    while i < n:
        if wikitext.startswith("{{", i):
            depth = 0
            j = i
            while j < n:
                if wikitext.startswith("{{", j):
                    depth += 1
                    j += 2
                    continue
                if wikitext.startswith("}}", j):
                    depth -= 1
                    j += 2
                    if depth == 0:
                        break
                    continue
                j += 1
            i = j
            continue
        out.append(wikitext[i])
        i += 1
    return "".join(out)


def clean_wikitext(wikitext: str) -> tuple[str, str]:
    footnotes: list[str] = []

    def _ref_repl(m: re.Match[str]) -> str:
        footnotes.append(m.group(1).strip())
        return ""

    text = re.sub(r"<ref[^>]*>(.*?)</ref>", _ref_repl, wikitext, flags=re.S | re.I)
    text = re.sub(r"<ref[^/]*/>", "", text, flags=re.I)
    text = strip_templates(text)
    text = re.sub(r"\[\[(?:File|Файл|Category|Категория|Image):[^\]\n]*\]\]", "", text, flags=re.I)
    text = re.sub(r"\[\[[^\|\]]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    # Keep section headers as structure markers.
    text = re.sub(r"^(={2,})\s*(.+?)\s*\1\s*$", r"[H] \2", text, flags=re.M)
    text = re.sub(r"^\*+\s*", "", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = modernize_orthography(text).strip()
    notes = ""
    if footnotes:
        notes = "\n\n---\nСНОСКИ\n" + "\n".join(f"[{i+1}] {t}" for i, t in enumerate(footnotes))
    return text, notes


def page_wikitext(title: str) -> tuple[str | None, str | None, int | None]:
    """Return (resolved_title, wikitext, pageid) or (None, None, None)."""
    data = http_get(
        {
            "action": "query",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "titles": title,
            "redirects": "1",
        }
    )
    pages = data.get("query", {}).get("pages", {})
    for pid, page in pages.items():
        if int(pid) < 0 or "missing" in page:
            return None, None, None
        revs = page.get("revisions") or []
        if not revs:
            return None, None, None
        slot = revs[0].get("slots", {}).get("main", {})
        content = slot.get("*") or revs[0].get("*")
        if not content:
            return None, None, None
        return page.get("title") or title, content, int(pid)
    return None, None, None


def page_parse_text(title: str) -> tuple[str | None, str]:
    """Rendered plaintext via action=parse (needed for Proofread <pages> PDF works)."""
    data = http_get(
        {
            "action": "parse",
            "page": title,
            "prop": "text",
            "disableeditsection": "1",
            "redirects": "1",
        },
        timeout=180,
    )
    parse = data.get("parse") or {}
    html = ((parse.get("text") or {}).get("*")) or ""
    if not html:
        return None, ""
    text = re.sub(r"<script[\s\S]*?</script>", " ", html, flags=re.I)
    text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&quot;", '"', text)
    text = re.sub(r"&#160;", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = modernize_orthography(text).strip()
    return parse.get("title") or title, text


def search_title(query: str) -> str | None:
    data = http_get(
        {
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srnamespace": "0",
            "srlimit": "5",
        }
    )
    hits = data.get("query", {}).get("search") or []
    if not hits:
        return None
    return hits[0].get("title")


def list_prefix_pages(prefix: str, limit: int = 500) -> list[str]:
    titles: list[str] = []
    cont: dict[str, str] = {}
    while len(titles) < limit:
        params = {
            "action": "query",
            "list": "allpages",
            "apprefix": prefix,
            "aplimit": "50",
            "apnamespace": "0",
        }
        params.update(cont)
        data = http_get(params)
        for row in data.get("query", {}).get("allpages") or []:
            t = row.get("title")
            if t:
                titles.append(t)
        if "continue" not in data:
            break
        cont = data["continue"]
        time.sleep(MIN_DELAY_SEC)
    return titles[:limit]


def choose_chapter_pages(work_title: str, all_pages: list[str]) -> list[str]:
    """Pick one modern edition's chapter leaves under a Wikisource work index."""
    if not all_pages:
        return []
    # Group by first path segment after the work title.
    groups: dict[str, list[str]] = {}
    bare: list[str] = []
    for t in all_pages:
        if not t.startswith(work_title + "/"):
            continue
        rest = t[len(work_title) + 1 :]
        first = rest.split("/", 1)[0]
        # Bare chapter under work root: Work/Глава I
        if re.match(r"^(Глава|Эпилог|Приложение)", first, flags=re.I):
            bare.append(t)
            continue
        groups.setdefault(first, []).append(t)

    def chapter_leaves(pages: list[str]) -> list[str]:
        leaves = [p for p in pages if ASSEMBLE_CHAPTER_RE.search(p) or re.search(r"Приложение", p)]
        # Keep only deepest leaves (have at least one slash after work).
        return sorted(set(leaves))

    preferred_keys = []
    for key in groups:
        if re.search(r"(СО|ПС|БС|Текст|текст|1959|1960|1962|1977|1978|1979|198)", key):
            preferred_keys.append(key)
    preferred_keys.sort()
    for key in preferred_keys:
        leaves = chapter_leaves(groups[key])
        if len(leaves) >= 2:
            return leaves
    bare_leaves = chapter_leaves(bare)
    if bare_leaves:
        return bare_leaves
    # Any edition with multiple chapterish pages
    for key, pages in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        leaves = chapter_leaves(pages)
        if len(leaves) >= 2:
            return leaves
    # Last resort: all non-index pages with deeper paths
    deep = [p for p in all_pages if p.count("/") >= 2]
    return deep or all_pages


def assemble_pages(label: str, pages: list[str], *, prefer_parse: bool = False) -> tuple[str, list[str]]:
    chunks: list[str] = []
    sources: list[str] = []
    print(f"  assemble {len(pages)} pages ({label}) parse={prefer_parse}")
    for i, t in enumerate(pages, 1):
        time.sleep(MIN_DELAY_SEC)
        body = ""
        notes = ""
        resolved = t
        if prefer_parse:
            resolved, body = page_parse_text(t)
            time.sleep(MIN_DELAY_SEC)
        else:
            resolved2, raw, _ = page_wikitext(t)
            resolved = resolved2 or t
            if raw and "<pages" in raw.lower():
                resolved, body = page_parse_text(t)
                time.sleep(MIN_DELAY_SEC)
            elif raw:
                body, notes = clean_wikitext(raw)
        if len(body) < 80:
            continue
        marker = " / ".join((resolved or t).split("/")[1:])
        chunks.append(f"[H] {marker}\n\n{body}{notes}")
        sources.append(resolved or t)
        if i % 10 == 0 or i == len(pages):
            print(f"  ... {i}/{len(pages)} assembled chars={sum(len(c) for c in chunks)}")
    if not chunks:
        raise FileNotFoundError(label)
    return "\n\n".join(chunks), sources


def looks_like_index(raw: str, cleaned: str, chapter_subs: list[str]) -> bool:
    """True when page is an edition hub and chapter leaves exist to assemble."""
    if chapter_subs and len(chapter_subs) >= 2:
        # Prefer assembly for multi-chapter works even if hub has some prose.
        if len(cleaned) < 12000:
            return True
        rel_links = len(re.findall(r"\[\[[^\]]*/[^\]]+\]\]", raw))
        if rel_links >= 5:
            return True
    rel_links = len(re.findall(r"\[\[[^\]]*/[^\]]+\]\]", raw))
    if rel_links >= 8 and len(cleaned) < 2500:
        return True
    if re.search(r"\{\{\s*Оглавление", raw, flags=re.I) and chapter_subs:
        return True
    return False


def fetch_work(page: str, assemble_prefix: str = "") -> tuple[str, str, list[str]]:
    """Return (resolved_main_title, cleaned_text, source_pages)."""
    if assemble_prefix.strip():
        pages = list_prefix_pages(assemble_prefix.strip(), limit=500)
        # War and Peace etc.: Proofread volumes are shallow Том N pages with <pages>.
        volume_roots = [t for t in pages if t.count("/") == 1 and re.search(r"/Том\s*\d+$", t)]
        if volume_roots:
            text, sources = assemble_pages(assemble_prefix, sorted(volume_roots), prefer_parse=True)
            return page, text, sources
        chapterish = [t for t in pages if ASSEMBLE_CHAPTER_RE.search(t)]
        pages = chapterish or [t for t in pages if t.count("/") >= 2] or pages
        if not pages:
            raise FileNotFoundError(assemble_prefix)
        text, sources = assemble_pages(assemble_prefix, pages)
        return page, text, sources

    resolved, raw, _ = page_wikitext(page)
    time.sleep(MIN_DELAY_SEC)
    if not raw:
        alt = search_title(page)
        time.sleep(MIN_DELAY_SEC)
        if alt:
            resolved, raw, _ = page_wikitext(alt)
            time.sleep(MIN_DELAY_SEC)
            page = alt or page
    if not raw:
        raise FileNotFoundError(page)
    work_title = resolved or page
    if raw and "<pages" in raw.lower():
        resolved_p, body = page_parse_text(work_title)
        time.sleep(MIN_DELAY_SEC)
        if len(body) >= 80:
            return resolved_p or work_title, body, [resolved_p or work_title]
    body, notes = clean_wikitext(raw)
    text = body + notes
    # Poem/template-heavy pages lose body in strip_templates — fall back to parse HTML.
    if len(body) < 200 and ("{{poem" in raw.lower() or "{{poem-on" in raw.lower() or len(raw) > 1500):
        resolved_p, parsed = page_parse_text(work_title)
        time.sleep(MIN_DELAY_SEC)
        if len(parsed) > len(text):
            return resolved_p or work_title, parsed, [resolved_p or work_title]
    sub = list_prefix_pages(work_title + "/", limit=500)
    chosen = choose_chapter_pages(work_title, sub)
    if looks_like_index(raw, body, chosen):
        try:
            assembled, sources = assemble_pages(work_title, chosen)
            return work_title, assembled, sources
        except FileNotFoundError:
            if len(text) >= 80:
                return work_title, text, [work_title]
            raise
    if len(text) < 60:
        raise FileNotFoundError(f"too short: {work_title}")
    return work_title, text, [work_title]



def load_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_outputs(
    out_root: Path,
    raw_root: Path,
    row: dict[str, str],
    text: str,
    sources: list[str],
    replaced_from: str | None,
) -> Path:
    author = row["author"].strip()
    title = row["title"].strip()
    slug = slugify(author, title)
    author_dir = out_root / slugify(author, author).split("_")[0]
    # keep readable author folder names
    author_dir = out_root / re.sub(r"[^\w\-]+", "_", author, flags=re.U)
    author_dir.mkdir(parents=True, exist_ok=True)
    txt_path = author_dir / f"{slug}.txt"
    meta_path = author_dir / f"{slug}.meta.json"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    # cache raw marker
    raw_root.mkdir(parents=True, exist_ok=True)
    (raw_root / f"{digest[:16]}.sha").write_text("\n".join(sources), encoding="utf-8")
    header = (
        f"# {title}\n"
        f"# Автор: {author}\n"
        f"# Год: {row.get('year','')}\n"
        f"# Жанр: {row.get('genre','')}\n"
        f"# Источник: Wikisource\n\n"
    )
    txt_path.write_text(header + text, encoding="utf-8")
    meta = {
        "author": author,
        "title": title,
        "year": row.get("year") or "",
        "genre": row.get("genre") or "",
        "collection_prefix": row.get("collection_prefix") or "classic_",
        "source_url": "https://ru.wikisource.org/wiki/"
        + urllib.parse.quote(sources[0].replace(" ", "_")),
        "source_pages": sources,
        "license": "public domain",
        "sha256": digest,
        "chars": len(text),
        "wikisource_page": row.get("wikisource_page") or "",
        "replaced_from": replaced_from,
        "upload_filename": f"{(row.get('collection_prefix') or 'classic_')}{slug}.txt",
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return txt_path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "corpus" / "ru_classic")
    ap.add_argument("--raw", type=Path, default=ROOT / "data" / "raw" / "wikisource")
    ap.add_argument("--limit", type=int, default=0, help="0 = all rows")
    ap.add_argument("--skip-existing", action="store_true", default=True)
    ap.add_argument("--no-skip-existing", action="store_true")
    args = ap.parse_args()
    skip_existing = not args.no_skip_existing

    rows = load_manifest(args.manifest)
    if args.limit > 0:
        rows = rows[: args.limit]
    args.out.mkdir(parents=True, exist_ok=True)
    args.raw.mkdir(parents=True, exist_ok=True)

    replacements: list[dict] = []
    failures: list[dict] = []
    used_fallback: dict[str, int] = {k: 0 for k in FALLBACKS}
    t0 = time.time()

    for idx, row in enumerate(rows, 1):
        author = row["author"].strip()
        title = row["title"].strip()
        page = (row.get("wikisource_page") or title).strip()
        assemble = (row.get("assemble_prefix") or "").strip()
        slug = slugify(author, title)
        author_dir = args.out / re.sub(r"[^\w\-]+", "_", author, flags=re.U)
        meta_path = author_dir / f"{slug}.meta.json"
        if skip_existing and meta_path.exists():
            print(f"[{idx}/{len(rows)}] SKIP existing {author} / {title}")
            continue

        print(f"[{idx}/{len(rows)}] FETCH {author} / {title}")
        replaced_from = None
        try:
            resolved, text, sources = fetch_work(page, assemble)
            if len(text) < 80 and not assemble:
                raise FileNotFoundError(f"too short: {page}")
        except Exception as exc:  # noqa: BLE001
            print(f"  ! miss {page}: {exc}")
            fb_list = FALLBACKS.get(author) or []
            i_fb = used_fallback.get(author, 0)
            ok = False
            while i_fb < len(fb_list):
                fb = fb_list[i_fb]
                used_fallback[author] = i_fb + 1
                i_fb += 1
                print(f"  -> replace with {fb[0]}")
                try:
                    time.sleep(MIN_DELAY_SEC)
                    resolved, text, sources = fetch_work(fb[1], "")
                    if len(text) < 80:
                        continue
                    replaced_from = f"{title} << {page}"
                    row = {
                        **row,
                        "title": fb[0],
                        "wikisource_page": fb[1],
                        "year": fb[2],
                        "genre": fb[3],
                    }
                    replacements.append(
                        {
                            "author": author,
                            "from_title": title,
                            "from_page": page,
                            "to_title": fb[0],
                            "to_page": fb[1],
                            "reason": str(exc),
                        }
                    )
                    ok = True
                    break
                except Exception as exc2:  # noqa: BLE001
                    print(f"  ! fallback miss: {exc2}")
            if not ok:
                failures.append({"author": author, "title": title, "page": page, "error": str(exc)})
                if len(failures) > MAX_REPLACEMENTS:
                    print("STOP: more than 10 unresolved misses", file=sys.stderr)
                    break
                continue

        path = write_outputs(args.out, args.raw, row, text, sources, replaced_from)
        print(f"  OK {path.name} chars={len(text)} sources={len(sources)}")

    summary = {
        "rows": len(rows),
        "replacements": replacements,
        "failures": failures,
        "elapsed_sec": round(time.time() - t0, 1),
        "out": str(args.out),
    }
    summary_path = args.out / "_fetch_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if len(failures) > MAX_REPLACEMENTS:
        return 2
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
