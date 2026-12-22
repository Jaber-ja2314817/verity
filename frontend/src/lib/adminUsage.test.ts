import { describe, expect, it } from "vitest";
import type { AdminKey } from "../types";
import { ownerName, recentMonths } from "./adminUsage";

describe("recentMonths", () => {
  it("counts back over the new year, in UTC", () => {
    expect(recentMonths(3, new Date("2027-01-31T23:30:00-05:00"))).toEqual(["2027-02", "2027-01", "2026-12"]);
    expect(recentMonths(12, new Date("2026-12-22T00:00:00Z")).at(-1)).toBe("2026-01");
  });
});

describe("ownerName", () => {
  const key = { id: "k1", name: "Newsroom" } as AdminKey;
  it("names what it can", () => {
    expect(ownerName("site", [])).toBe("Visitors without an account");
    expect(ownerName("key:k1", [key])).toBe("Key “Newsroom”");
    expect(ownerName("key:gone", [key])).toBe("Key gone");
    expect(ownerName("user:u:1", [key])).toBe("Account u:1");
    expect(ownerName("other", [key])).toBe("other");
  });
});
