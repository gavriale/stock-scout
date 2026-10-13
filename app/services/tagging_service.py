def extract_matched_keywords(description: str | None, keywords: list[str]) -> list[str]:
    """Second tagging signal: which configured keywords show up in a
    company's fundamentals description. Case-insensitive substring match --
    deliberately simple (no stemming/NLP), since this corroborates an
    existing seed-list tag rather than deciding one on its own for now.

    Returns keywords in the order they were configured, not the order they
    appear in the text, so results are stable and easy to compare across
    companies.
    """
    if not description:
        return []
    lowered = description.lower()
    return [keyword for keyword in keywords if keyword.lower() in lowered]
