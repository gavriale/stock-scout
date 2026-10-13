"""Extension point: LLM-based theme classification.

Not implemented -- left for you to add (per the project brief). Today,
app/services/tagging_service.py only does seed-list membership + keyword
substring matching (source="seed_list" / "keyword_score" on
CompanyThemeTag). A third source, "llm", is already accounted for in the
data model and is meant to plug in here: given a company's fundamentals
description (or, once Slice 3 lands, its actual 10-K Business section text),
ask an LLM whether/how strongly it belongs to a theme, and return a
confidence score the rest of the tagging flow can store the same way it
stores the other two signals.

Sketch of the shape this would take:

    def classify_company_theme_fit(
        description: str, theme_name: str, theme_keywords: list[str]
    ) -> float:
        '''Return a 0.0-1.0 confidence that `description` belongs to
        `theme_name`, via an LLM call instead of substring matching.'''
        raise NotImplementedError
"""
