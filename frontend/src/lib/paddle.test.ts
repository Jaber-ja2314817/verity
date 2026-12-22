import { describe, expect, it } from "vitest";
import { transactionFrom } from "./paddle";

describe("transactionFrom", () => {
  it("takes only a transaction id", () => {
    const from = (q: string) => transactionFrom(new URLSearchParams(q));
    expect(from("_ptxn=txn_01hv8wptq8987qeep44cyrewp9")).toBe("txn_01hv8wptq8987qeep44cyrewp9");
    expect(from("")).toBeNull();
    expect(from("_ptxn=")).toBeNull();
    expect(from("_ptxn=https://evil.example")).toBeNull();
  });
});
