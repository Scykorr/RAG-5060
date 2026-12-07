from apps.api.services.judge_parse import extract_json_object, normalize_judge_obj


def test_parse_fenced_json():
    raw = 'хорошо\n```json\n{"label":"correct","supported":true,"reason":"ok"}\n```\n'
    obj = extract_json_object(raw)
    assert obj and obj["label"] == "correct"
    n = normalize_judge_obj(obj)
    assert n["score"] == 1.0


def test_parse_think_and_trailing_comma():
    raw = '<think>hmm</think> {"label":"partial","supported":true,}'
    obj = extract_json_object(raw)
    assert obj is not None
    assert normalize_judge_obj(obj)["label"] == "partial"


def test_parse_single_quotes():
    raw = "{'label':'incorrect','supported':false,'reason':'x'}"
    obj = extract_json_object(raw)
    assert obj is not None
    assert normalize_judge_obj(obj)["score"] == 0.0


def test_parse_label_regex_fallback():
    raw = "Итого label=correct supported=true"
    obj = extract_json_object(raw)
    assert obj and obj["label"] == "correct"


def test_parse_score_as_string():
    n = normalize_judge_obj({"label": "weird", "score": "0.5", "supported": "true"})
    assert n["label"] == "partial"


def test_unparseable_none():
    assert extract_json_object("нет json здесь") is None
