"""OpenAPI contract loading, linting and live-schema drift comparison."""

import re
from pathlib import Path
from typing import Any, cast

import yaml
from openapi_spec_validator import validate

from agentos_tests.rules import is_money_name

HTTP_METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")
PATH_PREFIXES = ("/api/v1/", "/internal/v1/", "/mcp")
ERROR_REF_SUFFIX = "common/v1/components.yaml#/components/schemas/Error"
_PARAM = re.compile(r"\{[^}]+\}")

Operation = tuple[str, str]


def load(path: Path) -> dict[str, Any]:
    spec: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return spec


def validate_file(path: Path) -> None:
    """Raises when the document is not valid OpenAPI 3.x; relative $refs resolve from its file."""
    validate(cast(Any, load(path)), base_uri=path.resolve().as_uri())


def normalize_path(path: str) -> str:
    return _PARAM.sub("{}", path.rstrip("/") or "/")


def operations(spec: dict[str, Any]) -> dict[Operation, dict[str, Any]]:
    found: dict[Operation, dict[str, Any]] = {}
    for path, item in (spec.get("paths") or {}).items():
        for method in HTTP_METHODS:
            if isinstance(item, dict) and isinstance(item.get(method), dict):
                found[(method.upper(), path)] = item[method]
    return found


def _refs(node: Any) -> list[str]:
    if isinstance(node, dict):
        refs = [node["$ref"]] if isinstance(node.get("$ref"), str) else []
        for value in node.values():
            refs += _refs(value)
        return refs
    if isinstance(node, list):
        return [ref for item in node for ref in _refs(item)]
    return []


def _resolve_local(spec: dict[str, Any], node: Any) -> Any:
    seen = 0
    while isinstance(node, dict) and str(node.get("$ref", "")).startswith("#/") and seen < 10:
        target: Any = spec
        for part in node["$ref"][2:].split("/"):
            target = target.get(part, {}) if isinstance(target, dict) else {}
        node, seen = target, seen + 1
    return node


def _uses_common_error(spec: dict[str, Any], response: Any, depth: int = 0) -> bool:
    response = _resolve_local(spec, response)
    content = (response or {}).get("content") or {}
    if not content:
        return True
    for ref in _refs(content):
        if ref.endswith(ERROR_REF_SUFFIX) or (
            ref.endswith("#/components/schemas/Error") and ref.startswith("../")
        ):
            return True
        if (
            ref.startswith("#/")
            and depth < 5
            and _uses_common_error(spec, {"$ref": ref}, depth + 1)
        ):
            return True
    return False


def _money_problems(spec: dict[str, Any]) -> list[str]:
    problems: list[str] = []

    def visit(node: Any, where: str) -> None:
        if isinstance(node, dict):
            for name, sub in (node.get("properties") or {}).items():
                if isinstance(sub, dict) and is_money_name(name):
                    declared = sub.get("type")
                    kinds: set[str] = (
                        {declared}
                        if isinstance(declared, str)
                        else {str(item) for item in declared or []}
                    )
                    for branch in (sub.get("anyOf") or []) + (sub.get("oneOf") or []):
                        if isinstance(branch, dict) and isinstance(branch.get("type"), str):
                            kinds.add(branch["type"])
                    if kinds & {"number", "integer"}:
                        problems.append(
                            f"{where}.{name}: money must be a decimal string, not {sorted(kinds - {None})}"
                        )
            for key, value in node.items():
                visit(value, f"{where}.{key}" if key != "properties" else where)
        elif isinstance(node, list):
            for index, item in enumerate(node):
                visit(item, f"{where}[{index}]")

    visit(spec.get("components") or {}, "components")
    visit(spec.get("paths") or {}, "paths")
    return problems


def lint(spec: dict[str, Any], route_prefixes: list[str] | None = None) -> list[str]:
    """Repository rules on top of OpenAPI validity. `route_prefixes` are the module's routes."""
    problems: list[str] = []
    if not str(spec.get("openapi", "")).startswith("3.1."):
        problems.append(f"openapi must be 3.1.x, found {spec.get('openapi')!r}")
    if not re.fullmatch(
        r"[0-9]+\.[0-9]+\.[0-9]+", str((spec.get("info") or {}).get("version", ""))
    ):
        problems.append("info.version must be MAJOR.MINOR.PATCH")
    seen_ids: dict[str, str] = {}
    for (method, path), operation in operations(spec).items():
        where = f"{method} {path}"
        if not path.startswith(PATH_PREFIXES):
            problems.append(f"{where}: paths must start with one of {list(PATH_PREFIXES)}")
        operation_id = operation.get("operationId")
        if not operation_id:
            problems.append(f"{where}: missing operationId")
        elif operation_id in seen_ids:
            problems.append(
                f"{where}: operationId {operation_id} also used by {seen_ids[operation_id]}"
            )
        else:
            seen_ids[operation_id] = where
        responses = operation.get("responses") or {}
        if not any(str(code).startswith("2") for code in responses):
            problems.append(f"{where}: no 2xx response documented")
        for code, response in responses.items():
            if str(code)[0] in "45" and not _uses_common_error(spec, response):
                problems.append(f"{where}: {code} response must use the common Error schema")
        if route_prefixes is not None and not path.startswith("/internal/"):
            if not any(
                path == prefix or path.startswith(prefix + "/") for prefix in route_prefixes
            ):
                problems.append(f"{where}: not under any module.yaml route prefix {route_prefixes}")
    if route_prefixes is not None:
        public_paths = [path for _, path in operations(spec) if not path.startswith("/internal/")]
        for prefix in route_prefixes:
            if not any(path == prefix or path.startswith(prefix + "/") for path in public_paths):
                problems.append(f"route prefix {prefix} has no operation in the contract")
    problems += _money_problems(spec)
    return problems


def _parameters(
    spec: dict[str, Any], path_item: dict[str, Any], operation: dict[str, Any]
) -> set[tuple[str, str]]:
    params: set[tuple[str, str]] = set()
    for raw in list(path_item.get("parameters") or []) + list(operation.get("parameters") or []):
        param = _resolve_local(spec, raw)
        if isinstance(param, dict) and param.get("in") in ("path", "query"):
            name = "{}" if param["in"] == "path" else str(param.get("name"))
            params.add((str(param["in"]), name))
    return params


def drift(contract: dict[str, Any], live: dict[str, Any]) -> list[str]:
    """Differences between a reviewed contract and the schema a running service generates."""

    def index(spec: dict[str, Any]) -> dict[Operation, tuple[dict[str, Any], dict[str, Any]]]:
        result = {}
        for path, item in (spec.get("paths") or {}).items():
            if path.startswith("/health/"):
                continue
            for method in HTTP_METHODS:
                if isinstance(item, dict) and isinstance(item.get(method), dict):
                    result[(method.upper(), normalize_path(path))] = (item, item[method])
        return result

    documented, implemented = index(contract), index(live)
    problems = [
        f"{m} {p}: in the contract but not implemented"
        for m, p in sorted(documented.keys() - implemented.keys())
    ]
    problems += [
        f"{m} {p}: implemented but not in the contract"
        for m, p in sorted(implemented.keys() - documented.keys())
    ]
    for key in sorted(documented.keys() & implemented.keys()):
        (c_item, c_op), (l_item, l_op) = documented[key], implemented[key]
        where = f"{key[0]} {key[1]}"
        c_params, l_params = _parameters(contract, c_item, c_op), _parameters(live, l_item, l_op)
        if c_params != l_params:
            problems.append(
                f"{where}: parameters differ (contract {sorted(c_params)}, live {sorted(l_params)})"
            )
        c_ok = {str(code) for code in c_op.get("responses") or {} if str(code).startswith("2")}
        l_ok = {str(code) for code in l_op.get("responses") or {} if str(code).startswith("2")}
        if c_ok != l_ok:
            problems.append(
                f"{where}: success status codes differ (contract {sorted(c_ok)}, live {sorted(l_ok)})"
            )
        if ("requestBody" in c_op) != ("requestBody" in l_op):
            problems.append(f"{where}: request body presence differs")
    return problems


def breaking(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Removals that break existing clients of a published major version."""
    old_ops = {(method, normalize_path(path)) for method, path in operations(old)}
    new_ops = {(method, normalize_path(path)) for method, path in operations(new)}
    problems = [f"{method} {path}: operation removed" for method, path in sorted(old_ops - new_ops)]
    old_schemas = (old.get("components") or {}).get("schemas") or {}
    new_schemas = (new.get("components") or {}).get("schemas") or {}
    for name, schema in sorted(old_schemas.items()):
        if name not in new_schemas:
            problems.append(f"components.schemas.{name}: removed")
            continue
        old_props = (schema or {}).get("properties") or {}
        new_props = (new_schemas[name] or {}).get("properties") or {}
        problems += [
            f"components.schemas.{name}.{prop}: property removed"
            for prop in old_props
            if prop not in new_props
        ]
    return problems
