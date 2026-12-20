"""Pull only the display metadata of reusable cloud agents."""

import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml

type Agent = dict[str, str | None]
type Fetch = Callable[[str, str | None, dict[str, str]], Awaitable[list[Agent]]]
MAX_PAGES = 20
GITHUB = "https://api.github.com"
GITHUB_NAME = r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}"
GITHUB_REPO = r"[a-zA-Z0-9_.-]{1,100}"
GITHUB_SCOPE = re.compile(rf"^(?:enterprise:{GITHUB_NAME}|{GITHUB_NAME}(?:/{GITHUB_REPO})?)$")
DATAVERSE = re.compile(r"^https://[a-z0-9-]+\.crm[0-9]*\.dynamics\.com$", re.IGNORECASE)


def _text(value: object, limit: int) -> str | None:
    return (value.strip()[:limit] or None) if isinstance(value, str) else None


def _agent(
    identifier: str, name: object, description: object, model: object, updated: object
) -> Agent:
    if not isinstance(identifier, str) or not identifier or len(identifier) > 400:
        raise ValueError("Invalid agent identifier")
    return {
        "external_id": identifier,
        "name": _text(name, 120) or identifier[:120],
        "description": _text(description, 2000),
        "model": _text(model, 120),
        "updated_at": (
            datetime.fromtimestamp(updated, UTC).isoformat()
            if isinstance(updated, int)
            else datetime.fromisoformat(updated).isoformat()
            if isinstance(updated, str)
            else None
        ),
    }


class Inventory:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http

    async def json(self, url: str, **kwargs: Any) -> Any:
        response = await self.http.get(url, **kwargs)
        response.raise_for_status()
        return response.json()

    async def openai(
        self, token: str, _organization: str | None, _settings: dict[str, str]
    ) -> list[Agent]:
        headers = {"Authorization": f"Bearer {token}", "OpenAI-Beta": "agents=v1"}
        params: dict[str, str | int] = {"limit": 100}
        agents: list[Agent] = []
        for _ in range(MAX_PAGES):
            page = await self.json(
                "https://api.openai.com/v1/agents", headers=headers, params=params
            )
            agents.extend(
                _agent(a["id"], a.get("name"), None, a.get("model"), a.get("updated_at"))
                for a in page["data"]
            )
            if not page["has_more"]:
                return agents
            params["after"] = page["last_id"]
        raise ValueError("Agent page limit exceeded")

    async def anthropic(
        self, token: str, _organization: str | None, _settings: dict[str, str]
    ) -> list[Agent]:
        headers = {
            "x-api-key": token,
            "anthropic-version": "2026-10-21",
            "anthropic-beta": "managed-agents-2026-04-01",
        }
        params: dict[str, str | int] = {"limit": 100}
        agents: list[Agent] = []
        for _ in range(MAX_PAGES):
            page = await self.json(
                "https://api.anthropic.com/v1/agents", headers=headers, params=params
            )
            agents.extend(
                _agent(
                    a["id"], a["name"], a.get("description"), a["model"]["id"], a.get("updated_at")
                )
                for a in page["data"]
            )
            if not page.get("next_page"):
                return agents
            params["page"] = page["next_page"]
        raise ValueError("Agent page limit exceeded")

    async def copilot_studio(
        self, secret: str, _organization: str | None, settings: dict[str, str]
    ) -> list[Agent]:
        environment = settings["environment_url"]
        if not DATAVERSE.fullmatch(environment):
            raise ValueError("Invalid Dataverse environment")
        if settings.get("auth") == "oauth":
            # Signed-in connections pass a delegated Dataverse access token resolved by the worker.
            access_token = secret
        else:
            access_token = await self._client_credentials(secret, environment, settings)
        headers = {"Authorization": f"Bearer {access_token}", "Prefer": "odata.maxpagesize=100"}
        endpoint = f"{environment}/api/data/v9.2/bots"
        url = str(
            httpx.URL(
                endpoint,
                params={
                    "$select": "botid,name,modifiedon",
                    "$expand": "bot_botcomponent($select=description;$filter=componenttype eq 15)",
                },
            )
        )
        agents: list[Agent] = []
        for _ in range(MAX_PAGES):
            if url.split("?", 1)[0] != endpoint:
                raise ValueError("Invalid Dataverse pagination link")
            page = await self.json(url, headers=headers)
            agents.extend(
                _agent(
                    a["botid"],
                    a["name"],
                    next(
                        (
                            c["description"]
                            for c in a.get("bot_botcomponent", [])
                            if c.get("description")
                        ),
                        None,
                    ),
                    None,
                    a.get("modifiedon"),
                )
                for a in page["value"]
            )
            url = page.get("@odata.nextLink")
            if not url:
                return agents
        raise ValueError("Agent page limit exceeded")

    async def _client_credentials(
        self, secret: str, environment: str, settings: dict[str, str]
    ) -> str:
        response = await self.http.post(
            f"https://login.microsoftonline.com/{settings['tenant_id']}/oauth2/v2.0/token",
            data={
                "client_id": settings["client_id"],
                "client_secret": secret,
                "grant_type": "client_credentials",
                "scope": f"{environment}/.default",
            },
        )
        response.raise_for_status()
        return str(response.json()["access_token"])

    async def github(
        self, token: str, organization: str | None, _settings: dict[str, str]
    ) -> list[Agent]:
        if organization is None or not GITHUB_SCOPE.fullmatch(organization):
            raise ValueError("Invalid GitHub scope")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        entries: list[tuple[str, str]] = []
        if organization.startswith("enterprise:"):
            slug = organization.removeprefix("enterprise:")
            for number in range(1, MAX_PAGES + 1):
                page = await self.json(
                    f"{GITHUB}/enterprises/{slug}/copilot/custom-agents",
                    headers={**headers, "X-GitHub-Api-Version": "2026-03-10"},
                    params={"per_page": 100, "page": number},
                )
                items = page["custom_agents"] or []
                for item in items:
                    parts = urlparse(item["url"]).path.split("/")
                    if (
                        len(parts) < 3
                        or not re.fullmatch(GITHUB_NAME, parts[1])
                        or parts[2] != ".github-private"
                    ):
                        raise ValueError("Invalid enterprise agent repository")
                    entries.append((f"{parts[1]}/.github-private", item["file_path"]))
                if len(items) < 100:
                    break
            else:
                raise ValueError("Agent page limit exceeded")
        else:
            repositories = (
                [(organization, ".github/agents")]
                if "/" in organization
                else [
                    (f"{organization}/{name}", "agents") for name in (".github", ".github-private")
                ]
            )
            for repo, directory in repositories:
                path = f"{GITHUB}/repos/{repo}/contents/{directory}"
                response = await self.http.get(path, headers=headers)
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                entries.extend(
                    (repo, item["path"])
                    for item in response.json()
                    if item["type"] == "file" and item["name"].endswith(".md")
                )
        agents = []
        for repo, path in entries:
            if not re.fullmatch(r"(?:\.github/)?agents/[^/\\?#%]+\.md", path):
                raise ValueError("Invalid agent profile path")
            url = f"{GITHUB}/repos/{repo}/contents/{path}"
            response = await self.http.get(
                url, headers={**headers, "Accept": "application/vnd.github.raw+json"}
            )
            response.raise_for_status()
            lines = response.text.splitlines()
            if not lines or lines[0].strip() != "---":
                continue
            end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), 0)
            if not end:
                continue
            try:
                metadata = yaml.safe_load("\n".join(lines[1:end]))
            except yaml.YAMLError:
                continue
            if not isinstance(metadata, dict):
                continue
            commits = await self.json(
                f"{GITHUB}/repos/{repo}/commits",
                headers=headers,
                params={"path": path, "per_page": 1},
            )
            updated = commits[0]["commit"]["committer"]["date"] if commits else None
            filename = path.rsplit("/", 1)[-1].removesuffix(".md").removesuffix(".agent")
            agents.append(
                _agent(
                    f"{repo.lower()}:{path}",
                    metadata.get("name") or filename,
                    metadata.get("description"),
                    metadata.get("model"),
                    updated,
                )
            )
        return agents


def connectors(http: httpx.AsyncClient) -> dict[str, Fetch]:
    inventory = Inventory(http)
    return {
        "github_copilot": inventory.github,
        "openai": inventory.openai,
        "anthropic": inventory.anthropic,
        "copilot_studio": inventory.copilot_studio,
    }
