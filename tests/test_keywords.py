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


def test_nouns_written_together_become_one_compound():
    assert extract_keywords("인공지능 기술 개발") == ["인공지능", "기술", "개발"]
    assert "탄핵소추안" in extract_keywords("대법원장 탄핵소추안 국회 통과")
    # words separated by a space or punctuation stay separate
    assert extract_keywords("대법원장 조희대") == ["대법원장", "조희대"]


def test_compound_keeps_part_even_if_part_is_a_stopword():
    assert "개인정보" in extract_keywords("시중은행 개인정보 유출")  # 개인 alone is a stopword


def test_names_inside_compounds_stay_searchable():
    kws = extract_keywords("트럼프정부 관세")
    assert "트럼프정부" in kws and "트럼프" in kws


def test_glued_photo_credit_does_not_join_the_next_word():
    kws = extract_keywords("발언하고 있다./AFP연합뉴스인공지능(AI)이 확산")
    assert "인공지능" in kws
    assert not any("연합뉴스" in k for k in kws)


def test_compound_of_only_filler_words_is_dropped():
    assert extract_keywords("15일(현지시간) 정상회의") == ["정상회의"]
