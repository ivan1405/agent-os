from dataclasses import dataclass


@dataclass(eq=False)
class DistributionError(Exception):
    """A refused or failed operation.

    `code` is a common HTTP error code (contracts/http/common), `reason` a finer stable code used
    in the audit trail and MCP tool errors. `message` never contains secrets, arguments or outputs.
    """

    status: int
    code: str
    reason: str
    message: str
    details: list[dict[str, str]] | None = None

    def __post_init__(self) -> None:
        super().__init__(self.message)


def not_found(message: str = "Not found.", reason: str = "not_found") -> DistributionError:
    return DistributionError(404, "not_found", reason, message)


def conflict(reason: str, message: str) -> DistributionError:
    return DistributionError(409, "conflict", reason, message)


def precondition(reason: str, message: str) -> DistributionError:
    return DistributionError(412, "precondition_failed", reason, message)


def forbidden(
    reason: str, message: str, details: list[dict[str, str]] | None = None
) -> DistributionError:
    return DistributionError(403, "forbidden", reason, message, details)


def unavailable(dependency: str) -> DistributionError:
    return DistributionError(
        503,
        "dependency_unavailable",
        f"{dependency}_unavailable",
        f"The {dependency} service is unavailable; the request was denied.",
    )
