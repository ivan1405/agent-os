from agentos_service_kit import ApiError


class NotFoundError(ApiError):
    def __init__(self, message: str) -> None:
        super().__init__(404, "not_found", message)


class ConflictError(ApiError):
    def __init__(self, message: str) -> None:
        super().__init__(409, "conflict", message)


class ForbiddenError(ApiError):
    def __init__(self, message: str) -> None:
        super().__init__(403, "forbidden", message)


class BadRequestError(ApiError):
    def __init__(self, message: str) -> None:
        super().__init__(400, "bad_request", message)


class ValidationFailedError(ApiError):
    def __init__(self, field: str, issue: str) -> None:
        super().__init__(
            422, "validation_failed", "The request is invalid.", [{"field": field, "issue": issue}]
        )


class PreconditionFailedError(ApiError):
    def __init__(self, message: str, field: str, issue: str) -> None:
        super().__init__(412, "precondition_failed", message, [{"field": field, "issue": issue}])


class DependencyUnavailableError(ApiError):
    def __init__(self, dependency: str) -> None:
        super().__init__(
            503, "dependency_unavailable", f"{dependency} is unavailable; the action is denied."
        )
