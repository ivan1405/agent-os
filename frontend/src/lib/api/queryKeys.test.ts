import { describe, expect, it } from "vitest";
import { tenantKey } from "./queryKeys";

describe("tenantKey", () => {
  it("prefixes every key with the tenant so caches never mix tenants", () => {
    expect(tenantKey("t-1", "registry", "agents", { q: "x" })).toEqual([
      "t-1",
      "registry",
      "agents",
      { q: "x" },
    ]);
    expect(tenantKey("t-1", "registry")).not.toEqual(tenantKey("t-2", "registry"));
  });
});
