import { expect, test } from "@playwright/test";

test("sets a workspace before entering credentials", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "配置发布工具" }),
  ).toBeVisible();
  const workspaceSetup = page.locator(".login-bootstrap");
  const passwordLogin = page
    .locator(".login-method")
    .filter({ hasText: "账号密码登录" });
  await expect(workspaceSetup).toBeVisible();
  await expect(
    page.getByPlaceholder(/输入完整路径/),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "浏览选择目录" }),
  ).toBeVisible();
  expect(
    await workspaceSetup.evaluate(
      (element, passwordElement) =>
        Boolean(
          element.compareDocumentPosition(passwordElement as Node) &
            Node.DOCUMENT_POSITION_FOLLOWING,
        ),
      await passwordLogin.elementHandle(),
    ),
  ).toBe(true);
});
