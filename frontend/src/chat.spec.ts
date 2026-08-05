import { expect, test } from "vitest";

import { chatHistoryContent } from "./chat";

test("limits long document chat history messages", () => {
  const original = `begin-${"x".repeat(5000)}-end`;

  const result = chatHistoryContent(original);

  expect(result.length).toBeLessThanOrEqual(4000);
  expect(result).toContain("begin-");
  expect(result).toContain("-end");
  expect(result).toContain("已截断");
});
