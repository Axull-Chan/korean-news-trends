from process.keywords import extract_keywords, stopwords


def test_extracts_korean_nouns():
    kws = extract_keywords("삼성전자가 반도체 투자를 확대한다고 밝혔다")
    assert "반도체" in kws
    assert "투자" in kws


def test_stopwords_and_single_syllables_removed():
    kws = extract_keywords("오늘 기자가 뉴스에서 정부 것 수 등을 말했다")
    assert {"오늘", "기자", "뉴스", "것", "수", "등"}.isdisjoint(kws)
    assert "정부" in kws


def test_foreign_words_uppercased_and_unique():
    kws = extract_keywords("AI 반도체와 ai 서비스")
    assert kws.count("AI") == 1


def test_empty_text():
    assert extract_keywords("") == []


def test_stopword_file_loads():
    assert {"기자", "뉴스", "오늘"} <= stopwords()
