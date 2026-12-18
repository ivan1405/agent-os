"""Which Compose services a profile selection should start, derived from module manifests."""

from collections.abc import Iterable

from agentos_tests.repo import INFRASTRUCTURE_SERVICES, REPO_ROOT, Module
from agentos_tests.skips import compose_includes

ONE_SHOT_INFRASTRUCTURE = frozenset({"secrets-init", "postgres-provision", "nats-provision"})


def module_services(module: Module) -> set[str]:
    service = module.manifest["service"]
    services = {module.id}
    if service.get("database"):
        services.add(f"{module.id}-migrate")
    if service.get("worker"):
        services.add(f"{module.id}-worker")
    return services


def included(modules: Iterable[Module]) -> list[Module]:
    paths = set(compose_includes())
    return [module for module in modules if f"{module.id}/compose.yaml" in paths]


def selected(module: Module, profiles: Iterable[str]) -> bool:
    chosen = set(profiles)
    return (
        module.manifest["kind"] == "core"
        or "*" in chosen
        or module.manifest.get("profile") in chosen
    )


def expected_services(modules: Iterable[Module], profiles: Iterable[str] = ()) -> set[str]:
    chosen = tuple(profiles)
    services = set(INFRASTRUCTURE_SERVICES)
    if "frontend/compose.yaml" in compose_includes() and (REPO_ROOT / "frontend").is_dir():
        services.add("frontend")
    for module in included(modules):
        if selected(module, chosen):
            services |= module_services(module)
    return services


def one_shot(service: str) -> bool:
    return service in ONE_SHOT_INFRASTRUCTURE or service.endswith("-migrate")
