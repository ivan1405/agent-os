import { describe, expect, it } from "vitest";
import { canPerform, moduleState } from "./state";
import type { Capabilities, ModuleCapability } from "./types";

function caps(...modules: Partial<ModuleCapability>[]): Capabilities {
  return {
    tenant_id: "t1",
    principal: { user_id: "u1", role: "builder", platform_operator: false },
    generated_at: "2026-12-18T00:00:00Z",
    partial: false,
    modules: (modules.length ? modules : [{}]).map((m) => ({
      id: "finops",
      kind: "optional",
      available: true,
      licensed: true,
      actions: ["finops.cost.read"],
      reason: "available",
      ...m,
    })),
  };
}

describe("moduleState", () => {
  it("distinguishes unknown, unavailable, unlicensed, forbidden and available", () => {
    expect(moduleState({ ...caps(), modules: [] }, "finops")).toBe("unknown");
    expect(moduleState(caps(), "evaluations")).toBe("unknown");
    expect(moduleState(undefined, "finops")).toBe("unknown");
    expect(moduleState(caps({ available: false, licensed: false, actions: [] }), "finops")).toBe(
      "unavailable",
    );
    expect(moduleState(caps({ licensed: false, actions: [] }), "finops")).toBe("unlicensed");
    expect(moduleState(caps({ actions: [] }), "finops")).toBe("forbidden");
    expect(moduleState(caps(), "finops")).toBe("available");
  });
});

describe("canPerform", () => {
  it("needs an available, licensed module that grants the exact action", () => {
    expect(canPerform(caps(), "finops.cost.read")).toBe(true);
    expect(canPerform(caps(), "finops.budget.write")).toBe(false);
    expect(canPerform(caps({ licensed: false }), "finops.cost.read")).toBe(false);
    expect(canPerform(caps({ available: false }), "finops.cost.read")).toBe(false);
    expect(canPerform(undefined, "finops.cost.read")).toBe(false);
  });
});
