import { describe, expect, it } from "vitest";
import { emailProblem, keysNote, newPasswordProblem, tokenFromHash } from "./credentials";

describe("emailProblem", () => {
  it("accepts ordinary addresses and trims spaces", () => {
    expect(emailProblem(" name@example.com ")).toBeNull();
    expect(emailProblem("name+tag@mail.example.co.uk")).toBeNull();
  });
  it("explains what is wrong", () => {
    expect(emailProblem("  ")).toMatch(/Enter your email/);
    expect(emailProblem("name")).toMatch(/name@example\.com/);
    expect(emailProblem("a b@example.com")).toMatch(/name@example\.com/);
  });
});

describe("newPasswordProblem", () => {
  it("wants 10 to 200 characters", () => {
    expect(newPasswordProblem("123456789")).toMatch(/at least 10/);
    expect(newPasswordProblem("1234567890")).toBeNull();
    expect(newPasswordProblem("x".repeat(200))).toBeNull();
    expect(newPasswordProblem("x".repeat(201))).toMatch(/at most 200/);
  });
  it("counts characters the way the server does", () => {
    expect(newPasswordProblem("😀".repeat(9))).toMatch(/at least 10/);
    expect(newPasswordProblem("😀".repeat(10))).toBeNull();
  });
});

describe("tokenFromHash", () => {
  it("reads the token from the fragment of an emailed link", () => {
    expect(tokenFromHash("#token=abc-123_x")).toBe("abc-123_x");
    expect(tokenFromHash("#a=1&token=abc")).toBe("abc");
    expect(tokenFromHash("")).toBeNull();
    expect(tokenFromHash("#token=")).toBeNull();
    expect(tokenFromHash("#claim-2")).toBeNull();
  });
});

describe("keysNote", () => {
  it("says how many API keys a new password did not stop", () => {
    expect(keysNote(0, "here")).toBeNull();
    expect(keysNote(1, "on your account page")).toBe(
      "1 API key still works. You can revoke it on your account page.",
    );
    expect(keysNote(3, "above")).toBe("3 API keys still work. You can revoke them above.");
  });
});
