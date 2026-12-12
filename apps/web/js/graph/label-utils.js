/**
 * Topic-label helpers: stem-like wordform dedupe (frontend safety net).
 * Mirrors apps.api.services.graph_topic_labels.dedupe_wordforms.
 */
(function (global) {
  "use strict";

  const RU_ENDS = [
    "ами",
    "ями",
    "ого",
    "ему",
    "ому",
    "ыми",
    "ими",
    "ах",
    "ях",
    "ов",
    "ев",
    "ей",
    "ом",
    "ем",
    "ам",
    "ям",
    "ую",
    "юю",
    "ая",
    "яя",
    "ые",
    "ие",
    "ых",
    "их",
    "ой",
    "ий",
    "ый",
    "а",
    "я",
    "у",
    "ю",
    "е",
    "ы",
    "и",
    "о",
  ];
  const LAT_ENDS = ["ies", "es", "s", "ing", "ed"];

  function normRu(s) {
    return String(s || "")
      .toLowerCase()
      .replace(/ё/g, "е");
  }

  function stemRu(token) {
    const n = normRu(token);
    if (n.length < 5) return n;
    for (const end of RU_ENDS) {
      if (n.endsWith(end) && n.length - end.length >= 4) return n.slice(0, -end.length);
    }
    return n;
  }

  function wordformStemKey(token) {
    const n = normRu(token);
    if (!n) return "";
    if (/^[a-z0-9]+$/i.test(n)) {
      let s = n;
      if (s.length >= 5) {
        for (const end of LAT_ENDS) {
          if (s.endsWith(end) && s.length - end.length >= 4) {
            s = s.slice(0, -end.length);
            break;
          }
        }
      }
      return s;
    }
    let s = stemRu(n);
    while (s.length >= 6 && "аяуюыиеоё".includes(s[s.length - 1])) s = s.slice(0, -1);
    return s;
  }

  function dedupeWordforms(terms, maxN) {
    const best = new Map();
    const order = [];
    for (const raw of terms || []) {
      const t = String(raw || "").trim();
      if (!t) continue;
      let key = wordformStemKey(t) || t.toLowerCase();
      if (!best.has(key)) {
        best.set(key, t);
        order.push(key);
        continue;
      }
      const prev = best.get(key);
      if (t.length < prev.length || (t.length === prev.length && t.toLowerCase() < prev.toLowerCase())) {
        best.set(key, t);
      }
    }
    let out = order.map((k) => best.get(k));
    if (maxN != null) out = out.slice(0, Math.max(0, maxN));
    return out;
  }

  /** Polish a comma-separated topic label by collapsing same-stem terms. */
  function polishTopicLabel(label) {
    const s = String(label || "").trim();
    if (!s || !s.includes(",")) return s;
    const parts = s.split(",").map((p) => p.trim()).filter(Boolean);
    if (parts.length < 2) return s;
    return dedupeWordforms(parts).join(", ");
  }

  global.GraphLabelUtils = {
    wordformStemKey,
    dedupeWordforms,
    polishTopicLabel,
  };
})(typeof window !== "undefined" ? window : globalThis);
