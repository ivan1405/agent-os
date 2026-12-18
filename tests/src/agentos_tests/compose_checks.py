"""Consistency between module manifests and the assembled Compose model (AGENTS.md)."""

from collections.abc import Sequence
from typing import Any

from agentos_tests.repo import CORE_MODULES, INFRASTRUCTURE_SERVICES, Module

GATEWAY = "api-gateway"
SECRETS_TARGET = "/run/agentos"


def own_services(module_id: str) -> tuple[str, ...]:
    return (module_id, f"{module_id}-migrate", f"{module_id}-worker")


def _depends(service: dict[str, Any]) -> dict[str, str]:
    raw = service.get("depends_on") or {}
    if isinstance(raw, list):
        return {name: "service_started" for name in raw}
    return {
        name: str((spec or {}).get("condition", "service_started")) for name, spec in raw.items()
    }


def _service_rules(
    name: str, service: dict[str, Any], module: Module, allowed: set[str]
) -> list[str]:
    problems: list[str] = []
    profiles = list(service.get("profiles") or [])
    if module.optional and profiles != [module.profile]:
        problems.append(f"{name}: profiles {profiles} must be [{module.profile}]")
    if not module.optional and profiles:
        problems.append(f"{name}: core services run without a profile, found {profiles}")
    if service.get("container_name"):
        problems.append(f"{name}: fixed container_name breaks isolated projects")
    for port in service.get("ports") or []:
        if name != GATEWAY:
            problems.append(f"{name}: only {GATEWAY} publishes host ports")
        elif isinstance(port, dict) and port.get("host_ip") != "127.0.0.1":
            problems.append(f"{name}: host port {port.get('published')} must bind 127.0.0.1")
    for volume in service.get("volumes") or []:
        if not isinstance(volume, dict):
            continue
        source = str(volume.get("source", ""))
        if source.endswith("docker.sock"):
            problems.append(f"{name}: mounts the Docker socket")
        elif volume.get("type") == "bind":
            problems.append(f"{name}: bind mount {source}; host mounts belong in an opt-in overlay")
        elif source == "secrets":
            subpath = (volume.get("volume") or {}).get("subpath")
            if subpath != module.id or volume.get("read_only") is not True:
                problems.append(
                    f"{name}: secrets must be mounted read-only with subpath {module.id}"
                )
            if volume.get("target") != SECRETS_TARGET:
                problems.append(f"{name}: secrets must be mounted at {SECRETS_TARGET}")
    for dependency in sorted(_depends(service)):
        if dependency not in allowed:
            problems.append(
                f"{name}: depends_on {dependency}, outside infrastructure, Core and itself"
            )
    return problems


def module_compose_problems(model: dict[str, Any], module: Module) -> list[str]:
    services: dict[str, Any] = model.get("services") or {}
    main = services.get(module.id)
    if main is None:
        return [f"no service named {module.id} in the assembled Compose model"]
    spec = module.manifest.get("service") or {}
    required_core = [
        dependency
        for dependency in (module.manifest.get("dependencies") or {}).get("required") or []
        if dependency in CORE_MODULES
    ]
    allowed = set(INFRASTRUCTURE_SERVICES) | set(own_services(module.id)) | set(required_core)
    problems: list[str] = []
    for name in own_services(module.id):
        if name in services:
            problems += _service_rules(name, services[name], module, allowed)

    test = " ".join(str(part) for part in (main.get("healthcheck") or {}).get("test") or [])
    if spec.get("health", "/health/ready") not in test:
        problems.append(f"{module.id}: healthcheck must probe {spec.get('health')}")
    depends = _depends(main)
    events = module.manifest.get("events") or {}
    if (events.get("publishes") or events.get("consumes")) and depends.get(
        "nats-provision"
    ) != "service_completed_successfully":
        problems.append(f"{module.id}: must wait for nats-provision to complete")
    migrate = f"{module.id}-migrate"
    if spec.get("database"):
        if migrate not in services:
            problems.append(
                f"{migrate}: missing; stateful modules run migrations as a one-shot job"
            )
        else:
            if (
                _depends(services[migrate]).get("postgres-provision")
                != "service_completed_successfully"
            ):
                problems.append(f"{migrate}: must wait for postgres-provision to complete")
            if depends.get(migrate) != "service_completed_successfully":
                problems.append(f"{module.id}: must wait for {migrate} to complete")
    elif migrate in services:
        problems.append(f"{migrate}: stateless modules need no database or migrations")
    worker = f"{module.id}-worker"
    if spec.get("worker") and worker not in services:
        problems.append(f"{worker}: missing although service.worker is true")
    if not spec.get("worker") and worker in services:
        problems.append(f"{worker}: present although service.worker is false")
    return problems


def global_compose_problems(
    model: dict[str, Any], modules: Sequence[Module], *, frontend: bool
) -> list[str]:
    services: dict[str, Any] = model.get("services") or {}
    known = set(INFRASTRUCTURE_SERVICES) | ({"frontend"} if frontend else set())
    for module in modules:
        known |= set(own_services(module.id))
    problems = [
        f"{name}: not infrastructure and not declared by any module.yaml"
        for name in sorted(services)
        if name not in known
    ]
    profiles = {module.profile for module in modules if module.optional}
    for name, service in sorted(services.items()):
        for profile in service.get("profiles") or []:
            if profile not in profiles:
                problems.append(f"{name}: profile {profile} belongs to no optional module")
        if name in INFRASTRUCTURE_SERVICES and service.get("profiles"):
            problems.append(f"{name}: infrastructure runs in Core without a profile")
    return problems
