from wordcount import count_words


def test_count_words_splits_on_any_whitespace():
    assert count_words("one two\nthree\tfour") == 4


def test_count_words_of_empty_text_is_zero():
    assert count_words("") == 0
