from app.services.chunker import chunk_text


def test_short_text_is_a_single_chunk() -> None:
    assert chunk_text("one paragraph", max_chars=100) == ["one paragraph"]


def test_paragraphs_are_packed_until_the_limit() -> None:
    text = "aaaa\nbbbb\ncccc"

    # "aaaa\nbbbb" is 9 chars; adding "\ncccc" would make 14 > 10.
    assert chunk_text(text, max_chars=10) == ["aaaa\nbbbb", "cccc"]


def test_no_chunk_exceeds_the_limit_and_no_words_are_lost() -> None:
    long_paragraph = " ".join(f"word{i}" for i in range(200))

    chunks = chunk_text(long_paragraph, max_chars=100)

    assert all(len(c) <= 100 for c in chunks)
    assert " ".join(chunks).split() == long_paragraph.split()


def test_blank_lines_are_ignored_and_empty_input_gives_no_chunks() -> None:
    assert chunk_text("a\n\n   \nb", max_chars=100) == ["a\nb"]
    assert chunk_text("", max_chars=100) == []


def test_a_single_word_longer_than_the_limit_is_kept_whole() -> None:
    assert chunk_text("x" * 50, max_chars=10) == ["x" * 50]
