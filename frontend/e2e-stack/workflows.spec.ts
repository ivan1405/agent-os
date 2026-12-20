import {
  expect,
  test,
  type APIRequestContext,
  type Browser,
  type Locator,
  type Page,
} from "@playwright/test";

const PASSWORD = process.env.AGENTOS_DEV_PASSWORD ?? "agentos-dev";
const ADA = "ada@northwind.example";
const GRACE = "grace@northwind.example";
const OPERATOR = "operator@agentos.example";
const RUN = Date.now().toString(36).slice(-6);
const AGENT = `Expense Classifier ${RUN}`;
const DATASET = `Travel words ${RUN}`;
const SHOTS = process.env.AGENTOS_STACK_SHOTS ?? "test-results/stack-shots";
/** Folders the ingestion service mounts with synthetic Claude Code and Codex sessions. */
const FIXTURE_ROOTS = ["fixtures-claude-code", "fixtures-codex"];

test.describe.configure({ mode: "serial" });

async function signIn(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign in" })).toHaveCount(0);
  return page;
}

/** Modules the five workflows use; each must be licensed for Northwind. */
const NEEDED_MODULES = [
  "registry",
  "marketplace",
  "studio",
  "runtime",
  "ingestion",
  "finops",
  "observability",
  "evaluations",
  "governance",
  "distribution",
];

/**
 * Licenses every needed module for Northwind, whatever earlier runs or other suites left behind:
 * grants modules that have no licence yet, then reactivates suspended, revoked or expired ones.
 */
test.beforeAll(async ({ browser }) => {
  const operator = await signIn(browser, OPERATOR);
  await operator.goto("/admin/modules");
  await selectContaining(operator.getByRole("combobox", { name: /^Organization/ }), "Northwind");
  const grants = operator.getByRole("region", { name: "Licences" }).last();
  await expect(
    grants
      .getByRole("row")
      .nth(1)
      .or(grants.getByText("No licences", { exact: true })),
  ).toBeVisible();
  const rowFor = (name: string) =>
    grants.getByRole("row").filter({ has: operator.getByRole("cell", { name, exact: true }) });

  await operator.getByRole("button", { name: "Grant licence" }).click();
  let dialog = operator.getByRole("dialog", { name: "Grant licence" });
  const optionList = dialog.getByLabel(/^Module/).locator("option");
  const options: { id: string; name: string }[] = [];
  for (let i = 0; i < (await optionList.count()); i++) {
    const option = optionList.nth(i);
    options.push({
      id: (await option.getAttribute("value")) ?? "",
      name: ((await option.textContent()) ?? "").trim(),
    });
  }
  await dialog.getByRole("button", { name: "Cancel" }).click();
  const licensable = options.filter((o) => NEEDED_MODULES.includes(o.id));
  for (const { id, name } of licensable) {
    if ((await rowFor(name).count()) > 0) continue;
    await operator.getByRole("button", { name: "Grant licence" }).click();
    dialog = operator.getByRole("dialog", { name: "Grant licence" });
    await dialog.getByLabel(/^Module/).selectOption(id);
    await dialog.getByLabel(/^Reason/).fill("Workflow suite precondition.");
    await dialog.getByRole("button", { name: "Grant", exact: true }).click();
    await expect(operator.getByText(`${name} granted.`)).toBeVisible();
    await expect(rowFor(name)).toHaveCount(1);
  }

  for (const { name } of licensable) {
    const reactivate = rowFor(name).getByRole("button", { name: `Reactivate ${name}` });
    if ((await reactivate.count()) === 0) continue;
    await reactivate.first().click();
    const confirm = operator.getByRole("dialog", { name: `Reactivate ${name}?` });
    await confirm.getByLabel(/^Reason/).fill("Workflow suite precondition.");
    await confirm.getByRole("button", { name: "Reactivate licence" }).click();
    await expect(operator.getByText(`${name} reactivated.`)).toBeVisible();
  }
  await operator.context().close();

  const ada = await signIn(browser, ADA);
  await expect
    .poll(
      async () => {
        const response = await ada.request.get("/api/v1/me/capabilities");
        const body = (await response.json()) as { modules: { id: string; licensed: boolean }[] };
        return NEEDED_MODULES.filter((id) => !body.modules.find((m) => m.id === id)?.licensed);
      },
      { message: "Northwind modules still unlicensed", timeout: 90_000 },
    )
    .toEqual([]);
  await ada.context().close();
});

const heading = (page: Page, name: string) =>
  expect(page.getByRole("heading", { level: 1, name })).toBeVisible();

const shot = (page: Page, name: string) => page.screenshot({ path: `${SHOTS}/${name}.png` });

async function selectContaining(select: Locator, text: string) {
  const option = select.locator("option", { hasText: text }).first();
  await expect(option).toBeAttached();
  await select.selectOption((await option.getAttribute("value")) ?? "");
}

/** One JSON-RPC call to the gateway's MCP endpoint, as an MCP client would make it. */
async function mcp(request: APIRequestContext, credential: string, name: string, args: object) {
  const response = await request.post("/mcp/v1", {
    headers: {
      Authorization: `Bearer ${credential}`,
      Accept: "application/json, text/event-stream",
      "Content-Type": "application/json",
    },
    data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } },
  });
  expect(response.status()).toBe(200);
  const text = await response.text();
  const body = text.trimStart().startsWith("{")
    ? text
    : text
        .split("\n")
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5))
        .join("");
  const message = JSON.parse(body) as {
    result?: { isError?: boolean; structuredContent?: Record<string, unknown> };
  };
  expect(message.result?.isError ?? false).toBe(false);
  return message.result?.structuredContent ?? {};
}

test("1. Ada registers an external agent", async ({ browser }) => {
  const page = await signIn(browser, ADA);
  const name = `Partner Router ${RUN}`;
  await page.goto("/registry/new");
  await heading(page, "Register agent");
  await page.getByLabel(/^Name/).fill(name);
  await page.getByLabel(/^Description/).fill("Routes partner support tickets (workflow check).");
  await page.getByLabel(/^Endpoint URL/).fill("https://agents.example.com/router");
  await page.getByLabel(/^Provider/).fill("Example Partner");
  await page.getByRole("button", { name: "Register agent" }).click();
  await heading(page, name);
  await shot(page, "1-registered-agent");
  await page.goto(`/registry?q=${RUN}`);
  await expect(page.getByRole("region", { name: "Agents" }).getByText(name).first()).toBeVisible();
  await shot(page, "1-registry");
});

test("2. Ada authors, publishes, lists and runs an agent", async ({ browser }) => {
  const page = await signIn(browser, ADA);
  await page.goto("/studio");
  await page.getByRole("button", { name: "New agent" }).first().click();
  const create = page.getByRole("dialog", { name: "New agent" });
  await create.getByLabel(/^Name/).fill(AGENT);
  await create.getByLabel(/^Description/).fill("Classifies one expense line (workflow check).");
  await create.getByLabel(/^Instructions/).fill("Reply with one word that classifies the expense.");
  await create.getByLabel(/^Visibility/).selectOption("tenant");
  await create.getByRole("button", { name: "Create draft" }).click();
  await expect(page.getByText(`Draft created for ${AGENT}.`)).toBeVisible();

  const provider = page.getByLabel(/^Provider/);
  if ((await provider.inputValue()) !== "local") await provider.selectOption("local");
  await page.getByLabel(/^Model/).selectOption("deterministic");
  const save = page.getByRole("button", { name: "Save draft" });
  if (await save.isEnabled()) {
    await save.click();
    await expect(page.getByText(/^Saved revision \d+\.$/)).toBeVisible();
  }
  await page.getByRole("button", { name: /^Publish v1/ }).click();
  await page
    .getByRole("dialog", { name: `Publish ${AGENT} v1?` })
    .getByRole("button", { name: /^Publish/ })
    .click();
  await expect(page.getByText(new RegExp(`^Published ${AGENT} v1 from revision`))).toBeVisible();

  await page.getByLabel(/^Test input/).fill('{"text": "Taxi receipt 12.50"}');
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByLabel("Run output").first()).toBeVisible();
  await expect(page.getByText(/simulated/i).first()).toBeVisible();
  await shot(page, "2-studio-playground");

  await page.goto("/marketplace");
  await page.getByRole("button", { name: "List an agent" }).first().click();
  const list = page.getByRole("dialog", { name: "List an agent" });
  await selectContaining(list.getByLabel(/^Agent/), AGENT);
  const category = list.getByLabel(/^Category/);
  if (!(await category.inputValue()))
    await category.selectOption({ index: 1 }).catch(() => undefined);
  await list.getByRole("button", { name: "List agent" }).click();
  await expect(page.getByText(`${AGENT} is listed in the marketplace.`)).toBeVisible();
  await shot(page, "2-marketplace");
  await page.getByRole("button", { name: `Launch ${AGENT}` }).click();
  const launch = page.getByRole("dialog", { name: `Launch ${AGENT}` });
  await launch.getByRole("button", { name: "Launch", exact: true }).click();
  await launch.getByLabel(/^Input/).fill('{"text": "Hotel night 180.00"}');
  await launch.getByRole("button", { name: "Run v1" }).click();
  await expect(launch.getByLabel("Run output").first()).toBeVisible();
  await shot(page, "2-marketplace-launch");

  await page.goto("/runs");
  await expect(page.getByText(AGENT).first()).toBeVisible();
  await shot(page, "2-runs");
});

test("3. Ada views imported coding sessions and their cost", async ({ browser }) => {
  const page = await signIn(browser, ADA);
  await page.goto("/ingestion");
  await heading(page, "Ingestion");
  const importButton = page.getByRole("button", { name: /^(Import now|Importing…)$/ });
  await expect(page.getByText("No sources yet").or(importButton)).toBeVisible();
  for (const root of FIXTURE_ROOTS) {
    if ((await page.getByText(root, { exact: true }).count()) > 0) continue;
    await page.getByRole("button", { name: "Add source" }).click();
    const add = page.getByRole("dialog", { name: "Add source" });
    await selectContaining(add.getByLabel(/^Folder/), root);
    await add.getByRole("button", { name: "Add source" }).click();
    await expect(add).toHaveCount(0);
    await expect(page.getByText(root, { exact: true }).first()).toBeVisible();
  }
  const importNow = page.getByRole("button", { name: "Import now" });
  await expect(importButton).toBeVisible();
  if ((await importNow.count()) > 0 && (await importNow.isEnabled())) {
    await importNow.click();
    await expect(page.getByText("Import started for all enabled sources.")).toBeVisible();
  }
  const sessions = page.getByRole("region", { name: "Imported sessions" }).last();
  await expect(async () => {
    await page.reload();
    await expect(sessions.getByRole("row").nth(1)).toBeVisible({ timeout: 5_000 });
  }).toPass({ timeout: 90_000 });
  await shot(page, "3-ingestion");

  await page.goto("/budgets?tab=rates");
  await heading(page, "Budgets & rates");
  const prices = page.getByRole("region", { name: "Price versions" }).last();
  await expect(prices.or(page.getByText("No price versions"))).toBeVisible();
  await page.getByRole("button", { name: "New price version" }).click();
  const price = page.getByRole("dialog", { name: "New price version" });
  await price.getByLabel(/^Provider/).fill("anthropic");
  await price.getByLabel(/^Model/).fill("claude-sonnet-4-5");
  await price.getByLabel(/^Effective from/).fill("2026-01-01");
  await price.getByLabel(/^Uncached input/).fill("3.00");
  await price.getByLabel(/^Cache read/).fill("0.30");
  await price.getByLabel(/^Cache write/).fill("3.75");
  await price.getByLabel(/^Output/).fill("15.00");
  await price.getByRole("button", { name: "Create price version" }).click();
  await expect(page.getByText(/^Price version .* created for claude-sonnet-4-5\./)).toBeVisible();
  await page.getByRole("button", { name: "Reprice usage" }).click();
  const reprice = page.getByRole("dialog", { name: "Reprice usage" });
  await reprice.getByLabel(/^Reason/).fill("Apply the Anthropic list price to imported sessions");
  await reprice.getByRole("button", { name: "Reprice", exact: true }).click();
  await expect(page.getByText(/^Repriced [\d,]+ of [\d,]+ usage lines?\./)).toBeVisible();
  await shot(page, "3-reprice");

  await page.goto("/usage");
  await heading(page, "Usage & cost");
  await page.getByRole("combobox", { name: /^Date/ }).selectOption("90d");
  await expect(page.getByText("No usage in this period")).toHaveCount(0);
  const sonnet = page.getByRole("row").filter({ hasText: "claude-sonnet-4-5" }).first();
  await expect(async () => {
    await page.reload();
    await expect(sonnet).toContainText(/\$\d/, { timeout: 5_000 });
  }).toPass({ timeout: 90_000 });
  await shot(page, "3-usage");
});

test("4. Ada evaluates the agent, approves it for MCP and calls it through an MCP channel", async ({
  browser,
  request,
}) => {
  const ada = await signIn(browser, ADA);
  await ada.goto("/evaluations");
  await ada.getByRole("button", { name: "New dataset" }).click();
  const dataset = ada.getByRole("dialog", { name: "New dataset" });
  await selectContaining(dataset.getByLabel(/^Agent/), AGENT);
  await dataset.getByLabel(/^Name/).fill(DATASET);
  const cases = [
    ["taxi", "Taxi receipt 12.50"],
    ["train", "Train ticket 34.00"],
  ];
  for (const [i, [name, input]] of cases.entries()) {
    if (i > 0) await dataset.getByRole("button", { name: "Add case" }).click();
    await dataset.getByLabel(`Case ${i + 1} name`).fill(name!);
    await dataset.getByLabel(`Case ${i + 1} input`).fill(input!);
    await dataset.getByLabel(`Case ${i + 1} expected output`).fill("travel");
  }
  await dataset.getByRole("button", { name: "Create dataset" }).click();
  await expect(ada.getByText(`Created ${DATASET} with 2 cases.`)).toBeVisible();

  await ada.getByRole("button", { name: "Run evaluation" }).click();
  const evaluate = ada.getByRole("dialog", { name: "Run evaluation" });
  await selectContaining(evaluate.getByLabel(/^Dataset/), DATASET);
  const outputs = evaluate.getByLabel(/^Outputs/);
  await expect(outputs).toHaveValue(/case_id/);
  const template = JSON.parse(await outputs.inputValue()) as { case_id: string }[];
  expect(template).toHaveLength(2);
  await outputs.fill(JSON.stringify(template.map((c) => ({ ...c, output: "Travel" }))));
  await evaluate.getByRole("button", { name: "Run", exact: true }).click();
  await expect(ada.getByText(`${DATASET}: 2/2 passed on v1.`)).toBeVisible();
  await shot(ada, "4-evaluation");

  await ada.goto("/approvals?tab=policies");
  const requirements = ada.getByRole("region", { name: "Approval requirements" });
  const distribute = requirements.getByLabel("Publish to a channel");
  const alreadyRequired = await distribute.isChecked();
  if (!alreadyRequired) {
    await distribute.check();
    await requirements.getByRole("button", { name: "Save requirements" }).click();
    await expect(ada.getByText("Approval requirements saved.")).toBeVisible();
  }
  await ada.getByRole("button", { name: "New policy" }).click();
  const policy = ada.getByRole("dialog", { name: "New policy" });
  await policy.getByLabel(/^Name/).fill("MCP needs a passing evaluation");
  await policy.getByLabel(/^Channel/).selectOption("mcp");
  await policy.getByRole("button", { name: "Create policy" }).click();
  const created = ada.getByText("Created policy MCP needs a passing evaluation.");
  const exists = policy.getByText(/already exists/);
  await expect(created.or(exists)).toBeVisible();
  if (await exists.isVisible()) await policy.getByRole("button", { name: "Cancel" }).click();
  await shot(ada, "4-policies");

  const grace = await signIn(browser, GRACE);
  await grace.goto("/approvals");
  await grace.getByRole("button", { name: "Request approval" }).click();
  const ask = grace.getByRole("dialog", { name: "Request approval" });
  await selectContaining(ask.getByLabel(/^Agent/), AGENT);
  await expect(ask.getByLabel(/^Version/)).toHaveValue("1");
  await ask.getByLabel(/^Channel/).selectOption("mcp");
  await ask
    .getByLabel(/^Justification/)
    .fill("Expose the classifier to the finance team's MCP client.");
  await ask.getByRole("button", { name: "Request approval" }).click();
  await expect(
    grace.getByText(`Requested approval of ${AGENT} v1: Publish to a channel · MCP.`),
  ).toBeVisible();

  await ada.goto("/approvals");
  const request_ = ada.getByRole("region", { name: `${AGENT} v1 → MCP` });
  await expect(request_).toBeVisible();
  await shot(ada, "4-approval-request");
  await request_.getByRole("button", { name: "Approve" }).click();
  const decide = ada.getByRole("dialog", { name: /^Approve / });
  await decide.getByRole("button", { name: "Approve" }).click();
  await expect(ada.getByText(/approved for MCP\.$/)).toBeVisible();

  await ada.goto("/channels");
  await ada.getByRole("button", { name: "New channel" }).first().click();
  const channel = ada.getByRole("dialog", { name: "New channel" });
  await channel.getByLabel(/^Platform/).selectOption("mcp");
  await selectContaining(channel.getByLabel(/^Agent/), AGENT);
  await expect(channel.getByLabel(/^Version/)).toHaveValue("1");
  await channel.getByLabel(/^Display name/).fill(`${AGENT} over MCP`);
  await channel.getByRole("button", { name: "Create channel" }).click();
  await heading(ada, `${AGENT} over MCP`);
  await ada.getByRole("button", { name: "Run local test" }).click();
  await expect(ada.getByText(/passed\.$/).first()).toBeVisible();
  const enable = ada.getByRole("button", { name: "Enable" });
  if (await enable.isVisible()) await enable.click();
  await expect(ada.getByText("Active").first()).toBeVisible();
  await shot(ada, "4-mcp-channel");

  await ada.goto("/channels");
  await ada.getByRole("button", { name: "Issue credential" }).first().click();
  const issue = ada.getByRole("dialog", { name: "Issue MCP credential" });
  await issue.getByLabel(/^Name/).fill(`Workflow check ${RUN}`);
  await selectContaining(issue.getByLabel(/^Limit to channel/), `${AGENT} over MCP`);
  await issue.getByRole("button", { name: "Issue credential" }).click();
  const copy = ada.getByRole("dialog", { name: "Copy your credential" });
  const credential = (
    (await copy.getByRole("region", { name: "Credential" }).textContent()) ?? ""
  ).trim();
  expect(credential.length).toBeGreaterThan(20);
  await copy.getByRole("button", { name: "Done" }).click();

  const listed = await mcp(request, credential, "list_agents", {});
  const agents = (listed.agents ?? []) as { agent_id: string; name: string; version: number }[];
  const exposed = agents.find((a) => a.name === AGENT);
  expect(exposed?.version).toBe(1);
  const invoked = await mcp(request, credential, "invoke_agent", {
    agent_id: exposed!.agent_id,
    version: 1,
    input: { text: "Taxi receipt 12.50" },
  });
  expect(typeof invoked.run_id).toBe("string");

  await ada.goto("/runs");
  await expect(ada.getByText(AGENT).first()).toBeVisible();
  await shot(ada, "4-runs-after-mcp");

  if (!alreadyRequired) {
    await ada.goto("/approvals?tab=policies");
    await requirements.getByLabel("Publish to a channel").uncheck();
    await requirements.getByRole("button", { name: "Save requirements" }).click();
    await expect(ada.getByText("Approval requirements saved.")).toBeVisible();
  }
});

test("5. The operator suspends and reactivates a Northwind licence and Ada sees it", async ({
  browser,
}) => {
  const operator = await signIn(browser, OPERATOR);
  await operator.goto("/admin/modules");
  await selectContaining(operator.getByRole("combobox", { name: /^Organization/ }), "Northwind");
  const grants = operator.getByRole("region", { name: "Licences" }).last();
  const suspend = grants.getByRole("button", { name: /^Suspend / }).first();
  const module = ((await suspend.textContent()) ?? "").replace(/^Suspend/, "").trim();
  await suspend.click();
  const confirm = operator.getByRole("dialog", { name: `Suspend ${module}?` });
  await confirm.getByLabel(/^Reason/).fill("Workflow check: temporary suspension.");
  await confirm.getByRole("button", { name: "Suspend licence" }).click();
  await expect(operator.getByText(`${module} suspended.`)).toBeVisible();
  await shot(operator, "5-operator-suspended");

  const ada = await signIn(browser, ADA);
  await ada.goto("/admin/modules");
  const licences = ada.getByRole("region", { name: "Licences" }).last();
  const row = licences.getByRole("row").filter({ hasText: module });
  await expect(row).toContainText(/suspended/i);
  await shot(ada, "5-ada-suspended");

  await grants.getByRole("button", { name: `Reactivate ${module}` }).click();
  const back = operator.getByRole("dialog", { name: `Reactivate ${module}?` });
  await back.getByLabel(/^Reason/).fill("Workflow check finished.");
  await back.getByRole("button", { name: /^Reactivate/ }).click();
  await expect(operator.getByText(`${module} reactivated.`)).toBeVisible();
  await ada.reload();
  await expect(row).toContainText(/active/i);
  await shot(ada, "5-ada-reactivated");
});
