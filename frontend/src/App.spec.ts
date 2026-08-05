import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, expect, test, vi } from "vitest";

import App from "./App.vue";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
});

test("shows login screen when session is absent", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: false,
      status: 401,
      json: async () => ({ detail: "请先登录" }),
    }),
  );

  const wrapper = mount(App);
  await Promise.resolve();

  expect(wrapper.text()).toContain("配置发布工具");
  expect(wrapper.text()).toContain("自动识别登录");
  expect(wrapper.text()).toContain("账号密码登录");
});

test("allows adding a workspace before login when scanning finds none", async () => {
  let bootstrapped = false;
  const requests: { url: string; options?: RequestInit }[] = [];
  const response = (payload: object, ok = true, status = 200) => ({
    ok,
    status,
    json: async () => payload,
  });
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((input: RequestInfo, options?: RequestInit) => {
      const url = String(input);
      requests.push({ url, options });
      if (url === "/api/auth/me")
        return response({ detail: "请先登录" }, false, 401);
      if (url.startsWith("/api/auth/svn-cache"))
        return response({
          available: false,
          username: "",
          hasWorkspaces: bootstrapped,
        });
      if (url === "/api/auth/login")
        return response({ detail: "SVN账号或密码错误" }, false, 401);
      if (url === "/api/auth/bootstrap-workspace") {
        bootstrapped = true;
        return response({
          workspace: {
            id: 9,
            name: "客户端",
            path: "C:\\work\\客户端",
            kind: "client",
            revision: "1",
          },
        });
      }
      return response({});
    }),
  );

  const wrapper = mount(App);
  await flushPromises();
  expect(wrapper.text()).toContain("自动扫描未找到工作副本");

  await wrapper
    .find(".login-bootstrap input")
    .setValue("C:\\work\\客户端");
  await wrapper.find(".login-bootstrap .primary").trigger("click");
  await flushPromises();

  const bootstrapRequest = requests.find(
    (item) => item.url === "/api/auth/bootstrap-workspace",
  );
  expect(bootstrapRequest?.options?.headers).toMatchObject({
    "X-SVN-Tool-Bootstrap": "1",
  });
  expect(wrapper.find(".login-bootstrap").exists()).toBe(true);
  expect(wrapper.find(".login-bootstrap").text()).toContain(
    "登录前可以继续补充其他 SVN 工作副本",
  );
  expect(
    requests.some(
      (item) => item.url === "/api/auth/svn-cache?workspaceId=9",
    ),
  ).toBe(true);

  await wrapper
    .find('input[placeholder="SVN 账号（名字缩写）"]')
    .setValue("tester");
  await wrapper
    .find('input[placeholder="SVN 密码（通常为电脑密码）"]')
    .setValue("secret");
  await wrapper.find("form").trigger("submit");
  await flushPromises();
  const loginRequest = requests.find(
    (item) => item.url === "/api/auth/login",
  );
  expect(JSON.parse(String(loginRequest?.options?.body))).toMatchObject({
    username: "tester",
    password: "secret",
    workspace_id: 9,
  });
});

test("shows workspaces that have not been classified", async () => {
  const response = (payload: object) => ({
    ok: true,
    status: 200,
    json: async () => payload,
  });
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((input: RequestInfo) => {
      const url = String(input);
      if (url === "/api/auth/me")
        return response({ user: { id: 1, username: "tester", role: "admin" } });
      if (url === "/api/workspaces")
        return response({
          workspaces: [
            {
              id: 9,
              name: "rg",
              path: "E:\\rg",
              kind: "other",
              revision: "3",
            },
          ],
        });
      if (url === "/api/releases") return response({ releases: [] });
      if (url === "/api/integrations/tortoise")
        return response({ available: false });
      if (url === "/api/intent/settings")
        return response({
          serverAvailable: true,
          account: { configured: false, baseUrl: "", model: "" },
        });
      if (url === "/api/workspaces/9/files") return response({ files: [] });
      if (url === "/api/workspaces/9/status")
        return response({ files: [], svn: {} });
      return response({});
    }),
  );

  const wrapper = mount(App);
  await flushPromises();

  expect(wrapper.find(".workspace-tabs").text()).toContain("rg");
  expect(wrapper.find(".workspace-tabs").text()).toContain("E:\\rg");
});

test("shows grounded intent search results", async () => {
  const response = (payload: object) => ({
    ok: true,
    status: 200,
    json: async () => payload,
  });
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((input: RequestInfo) => {
      const url = String(input);
      if (url === "/api/auth/me")
        return response({ user: { id: 1, username: "tester", role: "admin" } });
      if (url === "/api/workspaces")
        return response({
          workspaces: [
            {
              id: 1,
              name: "客户端",
              path: "E:\\客户端",
              kind: "client",
              revision: "3",
            },
          ],
        });
      if (url === "/api/releases") return response({ releases: [] });
      if (url === "/api/intent/settings")
        return response({
          serverAvailable: true,
          account: { configured: false, baseUrl: "", model: "" },
        });
      if (url === "/api/workspaces/1/files")
        return response({ files: ["config/royal_config_c.txt"] });
      if (url === "/api/workspaces/1/status")
        return response({ files: [], svn: {} });
      if (url.startsWith("/api/workspaces/1/file?"))
        return response({
          path: "config/royal_config_c.txt",
          content: [
            ...Array.from({ length: 96 }, (_, index) => `line-${index + 1}`),
            '"rebateExcludeGames":[1,2,3],',
            "line-98",
          ].join("\n"),
          encoding: "utf-8",
          sha256: "hash",
          template: null,
        });
      if (url === "/api/intent-search")
        return response({
          results: [
            {
              workspaceId: 1,
              path: "config/royal_config_c.txt",
              field: "rebateExcludeGames",
              line: 97,
              evidence: '"rebateExcludeGames":[1,2,3],',
              reason: "返利排除游戏字段",
              confidence: 0.97,
              verified: true,
            },
            ...Array.from({ length: 5 }, (_, index) => ({
              workspaceId: 1,
              path: `config/related-${index + 1}.txt`,
              field: `relatedField${index + 1}`,
              line: index + 1,
              evidence: `related-${index + 1}=true`,
              reason: "关联配置",
              confidence: 0.8,
              verified: true,
            })),
          ],
          meta: { source: "llm" },
        });
      if (url === "/api/intent-feedback")
        return response({ id: 1, label: "relevant" });
      return response({});
    }),
  );

  const wrapper = mount(App);
  await flushPromises();
  await wrapper
    .find('.intent-input input')
    .setValue("royal 每周每日返利排除游戏");
  await wrapper.find(".intent-input button").trigger("click");
  await flushPromises();

  expect(wrapper.text()).toContain("rebateExcludeGames");
  expect(wrapper.text()).toContain("返利排除游戏字段");
  expect(wrapper.text()).toContain("97%");
  expect(wrapper.find(".intent-workspace-badge").text()).toBe("客户端");
  expect(wrapper.findAll(".intent-result-item")).toHaveLength(5);
  expect(wrapper.findAll(".intent-pagination button")).toHaveLength(2);

  await wrapper.find(".intent-feedback button").trigger("click");
  await flushPromises();
  expect(wrapper.find(".intent-feedback button").classes()).toContain("active");
  expect(wrapper.text()).toContain("后续 RAG 优化");

  await wrapper.findAll(".intent-pagination button")[1].trigger("click");
  expect(wrapper.findAll(".intent-result-item")).toHaveLength(1);
  expect(wrapper.text()).toContain("relatedField5");
  await wrapper.findAll(".intent-pagination button")[0].trigger("click");

  await wrapper.find(".intent-result-open").trigger("click");
  await flushPromises();

  const editor = wrapper.find<HTMLTextAreaElement>(".code-editor");
  expect(editor.classes()).toContain("intent-line-highlight");
  expect(editor.element.value.slice(
    editor.element.selectionStart,
    editor.element.selectionEnd,
  )).toBe('"rebateExcludeGames":[1,2,3],');

  await wrapper.find(".intent-results-header button").trigger("click");
  expect(wrapper.find(".intent-results").exists()).toBe(false);
});

test("keeps searched directory results collapsible", async () => {
  const response = (payload: object) => ({
    ok: true,
    status: 200,
    json: async () => payload,
  });
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((input: RequestInfo) => {
      const url = String(input);
      if (url === "/api/auth/me")
        return response({ user: { id: 1, username: "tester", role: "admin" } });
      if (url === "/api/workspaces")
        return response({
          workspaces: [
            {
              id: 1,
              name: "客户端",
              path: "E:\\客户端",
              kind: "client",
              revision: "3",
            },
          ],
        });
      if (url === "/api/releases") return response({ releases: [] });
      if (url === "/api/integrations/tortoise")
        return response({ available: true });
      if (url === "/api/intent/settings")
        return response({
          serverAvailable: true,
          account: { configured: false, baseUrl: "", model: "" },
        });
      if (url === "/api/workspaces/1/files")
        return response({
          files: [
            "config/v1.00/ad_config_c.txt",
            "config/v1.00/baseball_config_c.txt",
            "config/v1.01/byrule_config_c.txt",
          ],
        });
      if (url === "/api/workspaces/1/status")
        return response({ files: [], svn: {} });
      return response({});
    }),
  );

  const wrapper = mount(App);
  await flushPromises();
  await wrapper.find(".file-panel input").setValue("config");

  expect(wrapper.text()).toContain("ad_config_c.txt");
  const configFolder = wrapper
    .findAll(".tree-name")
    .find((item) => item.text().includes("config"));
  expect(configFolder?.text()).toContain("▾");

  await configFolder?.trigger("click");
  expect(wrapper.text()).not.toContain("ad_config_c.txt");
  expect(configFolder?.text()).toContain("▸");

  await configFolder?.trigger("click");
  expect(wrapper.text()).toContain("ad_config_c.txt");
});

test("marks pending changes and clears them after commit", async () => {
  let committed = false;
  const response = (payload: object) => ({
    ok: true,
    status: 200,
    json: async () => payload,
  });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((input: RequestInfo) => {
      const url = String(input);
      if (url === "/api/auth/me")
        return response({ user: { id: 1, username: "tester", role: "admin" } });
      if (url === "/api/workspaces")
        return response({
          workspaces: [
            {
              id: 1,
              name: "客户端",
              path: "E:\\客户端",
              kind: "client",
              revision: "3",
            },
          ],
        });
      if (url === "/api/releases") return response({ releases: [] });
      if (url === "/api/intent/settings")
        return response({
          serverAvailable: true,
          account: { configured: false, baseUrl: "", model: "" },
        });
      if (url === "/api/workspaces/1/files") return response({ files: [] });
      if (url === "/api/workspaces/1/status")
        return response({
          files: committed
            ? []
            : [{ path: "config.txt", item: "modified", revision: "3" }],
          remote: {
            hasUpdates: !committed,
            updates: committed
              ? []
              : [{ path: "server.txt", item: "modified", props: "none" }],
          },
        });
      if (url.startsWith("/api/workspaces/1/diff?"))
        return response({
          diff: [
            "Index: config.txt",
            "===================================================================",
            "--- config.txt (revision 3)",
            "+++ config.txt (working copy)",
            "@@ -1,2 +1,2 @@",
            "-feature.enabled=true",
            "+feature.enabled=false",
            " timeout=30",
          ].join("\n"),
        });
      if (url === "/api/workspaces/1/commit") {
        committed = true;
        return response({});
      }
      return response({});
    }),
  );

  const wrapper = mount(App);
  await flushPromises();

  expect(wrapper.find(".pending-dot").exists()).toBe(true);
  expect(wrapper.find(".update-directory-button").classes()).toContain(
    "has-remote-updates",
  );
  expect(wrapper.findAll(".change-row")).toHaveLength(1);

  await wrapper.find(".change-row button").trigger("click");
  await flushPromises();
  expect(wrapper.find(".diff-block").exists()).toBe(true);
  expect(wrapper.find(".diff-cell.removed code").text()).toBe(
    "feature.enabled=true",
  );
  expect(wrapper.find(".diff-cell.added code").text()).toBe(
    "feature.enabled=false",
  );

  await wrapper.find(".bottom-action button").trigger("click");
  await flushPromises();

  expect(wrapper.find(".pending-dot").exists()).toBe(false);
  expect(wrapper.find(".update-directory-button").classes()).not.toContain(
    "has-remote-updates",
  );
  expect(wrapper.findAll(".change-row")).toHaveLength(0);
  expect(wrapper.text()).toContain("客户端提交成功");
});

test("shows conflict action and grounded document chat citations", async () => {
  const chatRequests: Record<string, unknown>[] = [];
  const response = (payload: object) => ({
    ok: true,
    status: 200,
    json: async () => payload,
  });
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((input: RequestInfo, options?: RequestInit) => {
      const url = String(input);
      if (url === "/api/auth/me")
        return response({ user: { id: 1, username: "tester", role: "admin" } });
      if (url === "/api/workspaces")
        return response({
          workspaces: [
            {
              id: 1,
              name: "客户端",
              path: "E:\\客户端",
              kind: "client",
              revision: "8",
            },
          ],
        });
      if (url === "/api/releases") return response({ releases: [] });
      if (url === "/api/integrations/tortoise")
        return response({ available: true });
      if (url === "/api/intent/settings")
        return response({
          serverAvailable: true,
          account: { configured: false, baseUrl: "", model: "" },
        });
      if (url === "/api/workspaces/1/files")
        return response({ files: ["config.txt"] });
      if (url === "/api/workspaces/1/status")
        return response({
          files: [
            {
              path: "version.txt",
              item: "conflicted",
              revision: "8",
              artifacts: ["version.txt.mine", "version.txt.r8"],
            },
          ],
        });
      if (url.startsWith("/api/workspaces/1/file?"))
        return response({
          path: "config.txt",
          content: "feature.enabled=off",
          encoding: "utf-8",
          sha256: "a".repeat(64),
          template: null,
        });
      if (url.startsWith("/api/workspaces/1/history?"))
        return response({
          history: [
            {
              revision: "8",
              author: "tester",
              date: "2026-08-04T10:00:00",
              message: "disable feature",
            },
            {
              revision: "7",
              author: "tester",
              date: "2026-08-03T10:00:00",
              message: "enable feature",
            },
          ],
        });
      if (url.startsWith("/api/workspaces/1/file-at-revision?"))
        return response({
          content: "feature.enabled=on",
        });
      if (url.startsWith("/api/workspaces/1/diff-revisions?"))
        return response({
          diff: [
            "Index: config.txt",
            "===================================================================",
            "--- config.txt (revision 8)",
            "+++ config.txt (working copy)",
            "@@ -1 +1 @@",
            "-feature.enabled=on",
            "+feature.enabled=off",
          ].join("\n"),
        });
      if (url === "/api/document-chat") {
        chatRequests.push(JSON.parse(String(options?.body)));
        if (chatRequests.length === 3) {
          return new Promise((_, reject) => {
            options?.signal?.addEventListener("abort", () => {
              reject(new DOMException("Aborted", "AbortError"));
            });
          });
        }
        return response({
          answer: "建议先确认影响，再把开关改为 false。",
          citations: [
            {
              sourceId: "current-1",
              kind: "current_file",
              workspaceId: 1,
              workspaceName: "客户端",
              path: "config.txt",
              revision: "8",
              sha256: "a".repeat(64),
              lineStart: 1,
              lineEnd: 1,
              excerpt: "1: feature.enabled=true",
            },
          ],
          meta: { sourceCount: 1 },
        });
      }
      return response({});
    }),
  );

  const wrapper = mount(App);
  await flushPromises();

  expect(wrapper.find(".conflict-row").exists()).toBe(true);
  expect(wrapper.find(".conflict-details").text()).toContain("2 个冲突辅助文件已隐藏");
  expect(wrapper.find(".conflict-details button").text()).toBe("处理冲突");

  await wrapper.find(".tree-name").trigger("click");
  await flushPromises();

  const historyButton = wrapper
    .findAll(".edit-toolbar button")
    .find((button) => button.text() === "历史版本");
  await historyButton?.trigger("click");
  await flushPromises();
  await wrapper.find(".history-compare button").trigger("click");
  await flushPromises();
  expect(wrapper.find(".history-split-diff").exists()).toBe(true);
  expect(wrapper.find(".diff-column-heads").text()).toContain("r8（旧版本）");
  expect(wrapper.find(".diff-column-heads").text()).toContain("当前文件（新版本）");
  expect(
    wrapper.find(".diff-cell.removed .diff-segment-changed").text(),
  ).toBe("n");
  expect(
    wrapper.find(".diff-cell.added .diff-segment-changed").text(),
  ).toBe("ff");
  await wrapper.find(".history-dialog > header button").trigger("click");

  await wrapper.find(".chat-launcher").trigger("click");
  await wrapper.find(".chat-scope-toggle input").setValue(true);
  await wrapper.findAll(".chat-shortcuts button")[1].trigger("click");
  await flushPromises();

  expect(chatRequests[0].scope).toBe("cross_document");
  expect(wrapper.text()).toContain("建议先确认影响");
  expect(wrapper.find(".chat-citations button").text()).toContain("config.txt:1-1");
  expect(wrapper.find(".chat-citations code").text()).toContain(
    "feature.enabled=true",
  );
  expect(
    JSON.parse(
      localStorage.getItem("svn-tool:document-chat-history") || "[]",
    ),
  ).toHaveLength(2);

  await wrapper
    .find(".chat-message.assistant .chat-message-actions button")
    .trigger("click");
  await flushPromises();
  expect(chatRequests).toHaveLength(2);
  expect(wrapper.findAll(".chat-message")).toHaveLength(2);

  await wrapper
    .find(".chat-message.user .chat-message-actions button")
    .trigger("click");
  expect(wrapper.findAll(".chat-message")).toHaveLength(0);
  expect(
    wrapper.find<HTMLTextAreaElement>(".chat-panel footer textarea").element
      .value,
  ).toContain("针对当前配置给出修改建议");

  await wrapper.find(".chat-panel footer .primary").trigger("click");
  expect(wrapper.find(".chat-panel footer .danger-button").text()).toBe("停止");
  await wrapper.find(".chat-panel footer .danger-button").trigger("click");
  await flushPromises();
  expect(wrapper.text()).toContain("已停止本次回答");
});
