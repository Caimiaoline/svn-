import { afterEach, expect, test, vi } from "vitest";

import { api, formatApiError } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

test("formats FastAPI validation details as readable text", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: false,
      status: 422,
      json: async () => ({
        detail: [
          {
            loc: ["body", "history", 1, "content"],
            msg: "String should have at most 4000 characters",
          },
        ],
      }),
    }),
  );

  await expect(api("/api/document-chat")).rejects.toThrow(
    "history.1.content：String should have at most 4000 characters",
  );
});

test("formats object errors without object coercion", () => {
  expect(formatApiError({ message: "模型服务不可用" }, 502)).toBe(
    "模型服务不可用",
  );
});
