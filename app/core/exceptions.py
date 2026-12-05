class AppError(Exception):
    """Base for every error we raise on purpose and want turned into a
    structured JSON response (see app/core/error_handlers.py), instead of
    FastAPI's generic unhandled-exception 500.

    Comparable to a custom exception hierarchy feeding a Spring
    `@ControllerAdvice` / `@ExceptionHandler`, or ASP.NET's exception-
    handling middleware -- one place maps exception type to HTTP response.
    """

    status_code: int = 500

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class ThemeNotFoundError(AppError):
    status_code = 404


class CompanyNotFoundError(AppError):
    status_code = 404


class CompanyNotActiveError(AppError):
    """The company exists but hasn't passed the screen (or was never
    screened), so we don't spend SEC/embedding work on it. 409 Conflict:
    the request is fine, the resource's current state doesn't allow it.
    """

    status_code = 409


class ValuationRequiredError(AppError):
    """A brief is only offered for a company that has a stored valuation: the valuation is the
    product, and the brief reads the 10-K it stored. 409 Conflict: the request is fine, the
    company's current state (no valuation yet) does not allow it."""

    status_code = 409


class FilingNotFoundError(AppError):
    status_code = 404


class FilingParseError(AppError):
    """We got a filing but couldn't find any recognizable 10-K sections in
    it. Surfaced as an error rather than storing nothing (or guessing).
    """

    status_code = 422


class EmbeddingModelMismatchError(AppError):
    """The stored vectors came from a different embedding model than the one
    configured now, so comparing them would return meaningless rankings.
    """

    status_code = 409


class LlmNotConfiguredError(AppError):
    """BRIEF_PROVIDER asks for an LLM but its settings (for example the API
    key) are missing. 503: the service can't do this until it is configured.
    """

    status_code = 503


class UnauthorizedError(AppError):
    status_code = 401


class UpstreamProviderError(AppError):
    """An external dependency (market data, SEC, LLM) failed or returned
    something we can't trust. Never invent data to paper over this --
    surface it to the caller instead.
    """

    status_code = 502


class BudgetExceededError(AppError):
    """The Claude step spent more than its configured cap (config/valuation_ai.yaml), so the run
    was stopped. 402: the request is fine, it ran out of money."""

    status_code = 402


class ResearchIncompleteError(AppError):
    """The research loop ended without a valid submission (turn cap, search cap or bad output)."""

    status_code = 502


class JobNotFoundError(AppError):
    """A valuation job id nobody knows (jobs are kept in memory and lost on restart)."""

    status_code = 404


class ValuationNotStoredError(AppError):
    """No valuation has been built and stored for this ticker yet."""

    status_code = 404
