import { describe, expect, it } from "vitest";
import { safeNext, withNext } from "./nextPath";

describe("safeNext", () => {
  it("keeps paths on this site, with query and fragment", () => {
    expect(safeNext("/")).toBe("/");
    expect(safeNext("/pricing")).toBe("/pricing");
    expect(safeNext("/account?paid=1")).toBe("/account?paid=1");
    expect(safeNext("/c/abc#claim-2")).toBe("/c/abc#claim-2");
  });
  it("falls back to the account page when it is missing", () => {
    expect(safeNext(null)).toBe("/account");
    expect(safeNext("")).toBe("/account");
  });
  it.each([
    "https://evil.example",
    "//evil.example",
    "/\\evil.example",
    "\\\\evil.example",
    "javascript:alert(1)",
    "evil.example",
    "/\t/evil.example",
    "/\n/evil.example",
    "/\t\\evil.example",
    "/.//evil.example",
    "/x/..//evil.example",
    "/./\\evil.example",
  ])("refuses %j", (raw) => {
    expect(safeNext(raw)).toBe("/account");
  });
  it("does not go back to a sign-in page", () => {
    expect(safeNext("/login")).toBe("/account");
    expect(safeNext("/login/?next=/login")).toBe("/account");
    expect(safeNext("/x/../signup")).toBe("/account");
  });
});

describe("withNext", () => {
  it("adds the path only when it is not the default, and it survives the round trip", () => {
    expect(withNext("/login", "/account")).toBe("/login");
    const link = withNext("/login", "/account?paid=1");
    expect(safeNext(new URLSearchParams(link.split("?")[1]).get("next"))).toBe("/account?paid=1");
  });
});
