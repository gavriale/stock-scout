def chunk_text(text: str, max_chars: int) -> list[str]:
    """Split a section's text into chunks of at most `max_chars` characters.

    Paragraphs (lines) are packed together until the next one would overflow;
    a single paragraph longer than the limit is cut at word boundaries. No
    overlap between chunks -- the simplest thing that works (adding overlap
    is an exercise in docs/YOUR_TURN.md).

    Pure function: same input, same output, no DB or model involved.
    """
    chunks: list[str] = []
    current = ""
    for paragraph in text.split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        for piece in _split_long(paragraph, max_chars):
            if current and len(current) + 1 + len(piece) > max_chars:
                chunks.append(current)
                current = piece
            else:
                current = f"{current}\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    """Cut one oversized paragraph into pieces <= max_chars at spaces. A
    single "word" longer than the limit is kept whole rather than split
    mid-word.
    """
    if len(paragraph) <= max_chars:
        return [paragraph]
    pieces: list[str] = []
    current = ""
    for word in paragraph.split(" "):
        if current and len(current) + 1 + len(word) > max_chars:
            pieces.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current:
        pieces.append(current)
    return pieces
