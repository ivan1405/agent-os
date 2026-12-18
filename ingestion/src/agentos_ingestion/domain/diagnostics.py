"""Quarantine codes with fixed, content-free explanations."""

from typing import Literal

QuarantineCode = Literal[
    "invalid_json",
    "not_an_object",
    "record_too_large",
    "invalid_encoding",
    "invalid_timestamp",
    "invalid_usage",
    "missing_identity",
    "invalid_item",
    "unsupported_shape",
]

DETAILS: dict[str, str] = {
    "invalid_json": "The row is not valid JSON.",
    "not_an_object": "The row is valid JSON but not an object.",
    "record_too_large": "The row exceeds the configured record size limit.",
    "invalid_encoding": "The row is not valid UTF-8.",
    "invalid_timestamp": "A usage-bearing row has a missing or unparseable timestamp.",
    "invalid_usage": "A token counter is negative or not a whole number.",
    "missing_identity": "The row lacks the identifiers needed to deduplicate it.",
    "invalid_item": "The batch item does not match the normalized batch schema.",
    "unsupported_shape": "A known record type has fields of unexpected types.",
}


class QuarantineError(Exception):
    """Raised by a connector to quarantine one row; the import continues with the next row."""

    def __init__(self, code: QuarantineCode) -> None:
        super().__init__(code)
        self.code: QuarantineCode = code


ErrorCode = Literal[
    "root_unavailable",
    "root_not_authorized",
    "file_too_large",
    "file_unreadable",
    "link_outside_root",
    "too_many_files",
    "not_licensed",
    "licensing_unavailable",
    "internal_error",
]
ErrorAction = Literal["retry", "check_mount", "raise_limit", "contact_operator", "renew_license"]

ERRORS: dict[str, tuple[str, str]] = {
    "root_unavailable": ("The source root is not mounted or not readable.", "check_mount"),
    "root_not_authorized": (
        "The source root is no longer authorized for this tenant.",
        "contact_operator",
    ),
    "file_too_large": ("Some files exceed the configured file size limit.", "raise_limit"),
    "file_unreadable": ("Some files could not be read.", "retry"),
    "link_outside_root": (
        "Some links point outside the approved root and were skipped.",
        "contact_operator",
    ),
    "too_many_files": ("The source has more files than the configured limit.", "raise_limit"),
    "not_licensed": ("This workspace has no active ingestion license.", "renew_license"),
    "licensing_unavailable": ("Licensing could not be reached; the import did not run.", "retry"),
    "internal_error": ("The import stopped unexpectedly.", "retry"),
}
