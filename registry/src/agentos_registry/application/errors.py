from agentos_service_kit import ApiError


class RegistryError(ApiError):
    """A use-case failure with a stable error code from contracts/http/common."""

    status_code = 400
    error_code = "bad_request"

    def __init__(self, message: str, details: list[dict[str, str]] | None = None) -> None:
        super().__init__(self.status_code, self.error_code, message, details)


class BadRequest(RegistryError):
    status_code = 400
    error_code = "bad_request"


class Forbidden(RegistryError):
    status_code = 403
    error_code = "forbidden"


class NotFound(RegistryError):
    status_code = 404
    error_code = "not_found"


class Conflict(RegistryError):
    status_code = 409
    error_code = "conflict"


class PreconditionFailed(RegistryError):
    status_code = 412
    error_code = "precondition_failed"


class Invalid(RegistryError):
    status_code = 422
    error_code = "validation_failed"


AGENT_NOT_FOUND = "Agent not found."
