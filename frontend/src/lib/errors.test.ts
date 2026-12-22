import { describe, expect, it } from "vitest";
import { ApiError, errorFrom, writeInit } from "../api";
import { friendlyError } from "./errors";

describe("errorFrom", () => {
  it("uses the server's text, status and Retry-After", () => {
    const e = errorFrom(429, { detail: "Slow down." }, "412");
    expect([e.message, e.status, e.retryAfter]).toEqual(["Slow down.", 429, 412]);
  });
  it("has its own text when the answer did not come from Verity", () => {
    expect(errorFrom(502, null, null).message).toMatch(/having trouble/);
    expect(errorFrom(502, { detail: "The payment provider can't be reached." }, null).message).toBe(
      "The payment provider can't be reached.",
    );
    expect(errorFrom(422, { detail: [{ msg: "field required" }] }, null).message).toBe("Request failed (422).");
    expect(errorFrom(404, "<h1>nope</h1>", null).message).toBe("Request failed (404).");
  });
  it("ignores a Retry-After that is not a number of seconds", () => {
    expect(errorFrom(429, null, "Wed, 21 Oct 2026 07:28:00 GMT").retryAfter).toBeUndefined();
    expect(errorFrom(429, null, null).retryAfter).toBeUndefined();
  });
});

describe("friendlyError", () => {
  it("makes long waits readable", () => {
    expect(friendlyError(new ApiError("Please wait 412 seconds and try again.", 429, 412))).toBe(
      "Please wait about 7 minutes and try again.",
    );
  });
  it("adds the wait when the message does not say when to come back", () => {
    expect(friendlyError(new ApiError("Too many attempts.", 429, 600))).toBe(
      "Too many attempts. Try again in about 10 minutes.",
    );
    expect(friendlyError(new ApiError("Too many attempts.", 429, 40_000))).toBe(
      "Too many attempts. Try again in about 12 hours.",
    );
    const monthly = "You've used all 30 claims in your plan this month. They reset on the 1st (UTC).";
    expect(friendlyError(new ApiError(monthly, 429, 900_000))).toBe(monthly);
  });
  it("shows other server messages as they are and hides unexpected errors", () => {
    expect(friendlyError(new ApiError("Wrong email or password.", 401))).toBe("Wrong email or password.");
    expect(friendlyError(new TypeError("x is undefined"))).toBe("Something went wrong. Please try again.");
  });
});

describe("writeInit", () => {
  it("always carries the header the server asks for", () => {
    expect(writeInit("POST").headers).toEqual({ "X-Requested-With": "verity" });
    const init = writeInit("DELETE", { password: "x" }, { Accept: "text/event-stream" });
    expect(init.headers).toEqual({
      "X-Requested-With": "verity",
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    });
    expect(init.body).toBe('{"password":"x"}');
  });
  it("leaves out what is not set, such as the password when signing up by email", () => {
    expect(writeInit("POST", { email: "a@example.com", password: undefined }).body).toBe('{"email":"a@example.com"}');
  });
});
