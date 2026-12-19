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
    assert extract_keywords("정상회담 기술 개발") == ["정상회담", "기술", "개발"]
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
    assert "AI" in kws  # 인공지능 is counted as AI
    assert not any("연합뉴스" in k for k in kws)


def test_compound_of_only_filler_words_is_dropped():
    assert extract_keywords("15일(현지시간) 정상회의") == ["정상회의"]


def test_noun_forming_endings_are_kept():
    assert extract_keywords("독도 영유권 주장에 항의") == ["독도", "영유권", "항의"]
    kws = extract_keywords("대학생 지지율 하락, 인증제 확대")
    assert {"대학생", "지지율", "인증제"} <= set(kws)
    assert {"대학", "지지", "인증"}.isdisjoint(kws)


def test_other_endings_are_dropped():
    assert "판사" in extract_keywords("판사들 유감 표명")
    assert not any(k.endswith(("들", "적", "별")) for k in extract_keywords("의원들 정치적 단계별"))


def test_filler_stays_filler_with_an_ending():
    assert "개인" in stopwords()
    assert "개인화" not in extract_keywords("개인화 서비스")


def test_name_with_an_ending_stays_searchable():
    assert {"한국산", "한국"} <= set(extract_keywords("한국산 무기 수출"))


def test_name_the_model_does_not_know():
    for text in ("마러라고 도착", "마러라고서 회담", "마러라고에서 회담"):
        assert "마러라고" in extract_keywords(text), text


def test_abbreviations_count_as_the_full_term():
    assert extract_keywords("토허구역 지정, 토지거래허가구역 해제").count("토지거래허가구역") == 1
    assert "토허구역" not in extract_keywords("토허구역 지정")
    assert "토지거래허가제" in extract_keywords("토허제 확대")


def test_vague_words_and_bylines_are_dropped():
    kws = extract_keywords("18일(현지시각) 회담 시작, 활성화 필요성 본격화… 취재기자")
    assert kws == ["회담"]
    assert "시각장애인" in extract_keywords("시각장애인 안내견")  # only filler on its own


def test_ai_has_one_name():
    assert extract_keywords("인공지능 서비스, AI 반도체").count("AI") == 1
    assert "인공지능" not in extract_keywords("인공지능 기술 개발")
