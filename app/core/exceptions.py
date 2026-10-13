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


class UnauthorizedError(AppError):
    status_code = 401


class UpstreamProviderError(AppError):
    """An external dependency (market data, SEC, LLM) failed or returned
    something we can't trust. Never invent data to paper over this --
    surface it to the caller instead.
    """

    status_code = 502
