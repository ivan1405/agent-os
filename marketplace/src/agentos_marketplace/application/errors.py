from agentos_service_kit import ApiError


class MarketplaceError(ApiError):
    status_code = 400
    error_code = "bad_request"

    def __init__(self, message: str, details: list[dict[str, str]] | None = None) -> None:
        super().__init__(self.status_code, self.error_code, message, details)


class BadRequest(MarketplaceError):
    status_code = 400
    error_code = "bad_request"


class Forbidden(MarketplaceError):
    status_code = 403
    error_code = "forbidden"


class NotFound(MarketplaceError):
    status_code = 404
    error_code = "not_found"


class Conflict(MarketplaceError):
    status_code = 409
    error_code = "conflict"


class Invalid(MarketplaceError):
    status_code = 422
    error_code = "validation_failed"


class DependencyUnavailable(MarketplaceError):
    status_code = 503
    error_code = "dependency_unavailable"


class RegistryUnavailable(Exception):
    """The registry could not answer; callers fail closed."""


LISTING_NOT_FOUND = "Listing not found."
AGENT_NOT_FOUND = "Agent not found."
