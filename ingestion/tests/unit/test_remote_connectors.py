import httpx
import pytest

from agentos_ingestion.connectors.remote import connectors


async def test_openai_lists_reusable_project_agents_without_instructions() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/agents"
        assert request.headers["openai-beta"] == "agents=v1"
        assert request.headers["authorization"] == "Bearer project-key"
        after = request.url.params.get("after")
        seen.append(after)
        if after:
            return httpx.Response(200, json={"data": [], "has_more": False})
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "agent_1",
                        "name": "Lab Notes",
                        "model": "gpt-5",
                        "instructions": "Discard this",
                        "metadata": {"secret": "Discard this too"},
                        "updated_at": 1,
                    }
                ],
                "has_more": True,
                "last_id": "agent_1",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await connectors(client)["openai"]("project-key", None, {}) == [
            {
                "external_id": "agent_1",
                "name": "Lab Notes",
                "description": None,
                "model": "gpt-5",
                "updated_at": "1970-01-01T00:00:01+00:00",
            }
        ]
    assert seen == [None, "agent_1"]


async def test_anthropic_reads_managed_agent_fields() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/agents"
        assert request.headers["anthropic-beta"] == "managed-agents-2026-04-01"
        assert request.headers["x-api-key"] == "workspace-key"
        if request.url.params.get("page") == "next-page":
            return httpx.Response(200, json={"data": [], "next_page": None})
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "agent_managed",
                        "name": "Tickets",
                        "description": "Routes tickets.",
                        "model": {"id": "claude-model"},
                        "system": "Do not save this",
                        "updated_at": "2026-10-25T10:30:00Z",
                    }
                ],
                "next_page": "next-page",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await connectors(client)["anthropic"]("workspace-key", None, {}) == [
            {
                "external_id": "agent_managed",
                "name": "Tickets",
                "description": "Routes tickets.",
                "model": "claude-model",
                "updated_at": "2026-10-25T10:30:00+00:00",
            }
        ]


async def test_dataverse_uses_application_token_and_projects_agent_fields() -> None:
    settings = {
        "tenant_id": "7e31ad65-b60a-4e29-9edc-87b2d865a843",
        "client_id": "87ddabcd-d96b-40bc-b251-7f325b32e159",
        "environment_url": "https://example.crm.dynamics.com",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            assert request.url.host == "login.microsoftonline.com"
            assert request.url.path == f"/{settings['tenant_id']}/oauth2/v2.0/token"
            assert b"grant_type=client_credentials" in request.content
            assert b"client_secret=entra-secret" in request.content
            return httpx.Response(200, json={"access_token": "dataverse-token"})
        assert request.url.host == "example.crm.dynamics.com"
        assert request.url.path == "/api/data/v9.2/bots"
        assert request.headers["authorization"] == "Bearer dataverse-token"
        assert request.url.params["$select"] == "botid,name,modifiedon"
        assert request.url.params["$expand"] == (
            "bot_botcomponent($select=description;$filter=componenttype eq 15)"
        )
        return httpx.Response(
            200,
            json={
                "value": [
                    {
                        "botid": "bot-1",
                        "name": "Support",
                        "bot_botcomponent": [
                            {"description": "Answers FAQs.", "data": "Do not save this"}
                        ],
                        "modifiedon": "2026-11-02T08:00:00Z",
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await connectors(client)["copilot_studio"]("entra-secret", None, settings) == [
            {
                "external_id": "bot-1",
                "name": "Support",
                "description": "Answers FAQs.",
                "model": None,
                "updated_at": "2026-11-02T08:00:00+00:00",
            }
        ]

    def wrong_origin(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "dataverse-token"})
        assert request.url.host == "example.crm.dynamics.com"
        return httpx.Response(200, json={"value": [], "@odata.nextLink": "https://wrong.example/"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(wrong_origin)) as client:
        with pytest.raises(ValueError, match="Invalid Dataverse pagination link"):
            await connectors(client)["copilot_studio"]("entra-secret", None, settings)


@pytest.mark.parametrize("scope", ["sample/toolbox", "sample", "enterprise:sample"])
async def test_github_reads_custom_agent_frontmatter_only(scope: str) -> None:
    repo = {
        "sample/toolbox": "sample/toolbox",
        "sample": "sample/.github",
        "enterprise:sample": "sample/.github-private",
    }[scope]
    directory = ".github/agents" if scope == "sample/toolbox" else "agents"
    path = f"{directory}/triage.agent.md"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer github-token"
        assert request.url.host == "api.github.com"
        request_path = request.url.path
        if request_path == "/enterprises/sample/copilot/custom-agents":
            return httpx.Response(
                200,
                json={
                    "custom_agents": [
                        {
                            "file_path": path,
                            "url": f"https://github.com/{repo}/blob/main/{path}",
                        }
                    ]
                },
            )
        if request_path == f"/repos/{repo}/contents/{directory}":
            return httpx.Response(
                200,
                json=[
                    {
                        "type": "file",
                        "path": path,
                        "name": "triage.agent.md",
                    }
                ],
            )
        if request_path == f"/repos/{repo}/contents/{path}":
            assert request.headers["accept"] == "application/vnd.github.raw+json"
            return httpx.Response(
                200,
                text="---\nname: Triage\ndescription: Sorts issues.\nmodel: Model A\n---\nPrivate prompt",
            )
        if request_path == f"/repos/{repo}/commits":
            assert request.url.params["path"] == path
            return httpx.Response(
                200,
                json=[
                    {
                        "commit": {"committer": {"date": "2026-12-10T12:00:00Z"}},
                    }
                ],
            )
        assert request_path == "/repos/sample/.github-private/contents/agents"
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await connectors(client)["github_copilot"]("github-token", scope, {}) == [
            {
                "external_id": f"{repo}:{path}",
                "name": "Triage",
                "description": "Sorts issues.",
                "model": "Model A",
                "updated_at": "2026-12-10T12:00:00+00:00",
            }
        ]


async def test_signed_in_dataverse_uses_the_delegated_token_without_client_credentials() -> None:
    settings = {"auth": "oauth", "environment_url": "https://example.crm.dynamics.com"}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.headers["authorization"] == "Bearer delegated-token"
        return httpx.Response(200, json={"value": [{"botid": "bot-1", "name": "Support"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        agents = await connectors(client)["copilot_studio"]("delegated-token", None, settings)
    assert [agent["external_id"] for agent in agents] == ["bot-1"]
