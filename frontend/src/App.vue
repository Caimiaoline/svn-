<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { api, setCsrfToken } from "./api";
import { chatHistoryContent } from "./chat";

type User = { id: number; username: string; role: string };
type Workspace = {
  id: number;
  name: string;
  path: string;
  kind: "client" | "server" | "other";
  revision: string;
};
type Change = {
  path: string;
  item: string;
  revision: string;
  artifacts?: string[];
};
type RemoteStatus = {
  hasUpdates: boolean;
  updates: { path: string; item: string; props: string }[];
};
type WorkspaceStatus = {
  files: Change[];
  remote?: RemoteStatus;
};
type Step = { name: string; status: string; output: string; revision: string };
type Release = {
  id: number;
  title: string;
  description: string;
  status: string;
  clientWorkspaceId: number;
  serverWorkspaceId: number;
  clientRevision: string;
  serverRevision: string;
  failureReason: string;
  steps: Step[];
};
type FilePayload = {
  path: string;
  content: string;
  encoding: string;
  sha256: string;
  template: string | null;
};
type TreeNode = {
  name: string;
  path: string;
  type: "folder" | "file";
  children: TreeNode[];
};
type TreeRow = { node: TreeNode; depth: number };
type Favorite = { workspaceId: number; path: string };
type HistoryEntry = {
  revision: string;
  author: string;
  date: string;
  message: string;
};
type IntentResult = {
  workspaceId: number;
  path: string;
  field: string;
  line: number;
  evidence: string;
  reason: string;
  confidence: number;
  verified: boolean;
  feedback?: "relevant" | "irrelevant";
};
type ChatCitation = {
  sourceId: string;
  kind: "current_file" | "config_file" | "documentation" | "rag_document";
  workspaceId: number;
  workspaceName: string;
  path: string;
  revision: string;
  sha256: string;
  lineStart: number;
  lineEnd: number;
  excerpt: string;
};
type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: ChatCitation[];
  sourceCount?: number;
  model?: string;
  workspaceId?: number;
  path?: string;
  stopped?: boolean;
};
type DiffRow = {
  oldNumber: number | null;
  newNumber: number | null;
  oldText: string;
  newText: string;
  oldSegments: DiffSegment[];
  newSegments: DiffSegment[];
  oldKind: "context" | "removed" | "empty";
  newKind: "context" | "added" | "empty";
};
type DiffSegment = { text: string; changed: boolean };
type DiffBlock = { header: string; rows: DiffRow[] };

const user = ref<User | null>(null);
const cachedUsername = ref("");
const cacheAvailable = ref(false);
const cacheError = ref("");
const hasWorkspaces = ref(true);
const loginUsername = ref("");
const loginPassword = ref("");
const bootstrapWorkspacePath = ref("");
const bootstrapNotice = ref("");
const loginWorkspaceId = ref<number | null>(null);
const tortoiseAuthOpened = ref(false);
const busy = ref(false);
const busyText = ref("");
const error = ref("");
const notice = ref("");

const workspaces = ref<Workspace[]>([]);
const releases = ref<Release[]>([]);
const activeRelease = ref<Release | null>(null);
const releaseNote = ref("");
const clientWorkspaceId = ref(0);
const serverWorkspaceId = ref(0);

const selectedWorkspaceId = ref(0);
const files = ref<string[]>([]);
const fileSearch = ref("");
const fileView = ref<"all" | "favorites">("all");
const favorites = ref<Favorite[]>([]);
const expandedFolders = ref<Set<string>>(new Set());
const collapsedSearchFolders = ref<Set<string>>(new Set());
const changes = ref<Change[]>([]);
const remoteHasUpdates = ref(false);
const selectedPaths = ref<string[]>([]);
const currentFile = ref<FilePayload | null>(null);
const editorContent = ref("");
const editorMode = ref<"text" | "template">("text");
const templateFields = ref<{ key: string; value: string }[]>([]);
const diffText = ref("");
const diffPath = ref("");
const showSettings = ref(false);
const manualWorkspacePath = ref("");
const showHistory = ref(false);
const historyEntries = ref<HistoryEntry[]>([]);
const historyRevision = ref("");
const compareFromRevision = ref("");
const compareToRevision = ref("working");
const historyContent = ref("");
const historyDiff = ref("");
const codeEditor = ref<HTMLTextAreaElement | null>(null);
const editPanel = ref<HTMLElement | null>(null);
const highlightedIntentLine = ref<number | null>(null);
const intentQuery = ref("");
const intentResults = ref<IntentResult[]>([]);
const intentSource = ref("");
const intentPage = ref(1);
const commitFeedback = ref("");
const tortoiseAvailable = ref(false);
const showChat = ref(false);
const chatQuestion = ref("");
const chatMessages = ref<ChatMessage[]>(loadChatMessages());
const chatBusy = ref(false);
const chatAdvanced = ref(localStorage.getItem("svn-tool:chat-advanced") === "true");
const chatCrossDocument = ref(
  localStorage.getItem("svn-tool:chat-cross-document") === "true",
);
const chatFreeModel = ref("DeepSeek-V4-Pro");
const chatAdvancedModel = ref("gpt-5.6-sol");
let chatAbortController: AbortController | null = null;
let generationPollId = 0;
let conflictPollId = 0;
const llmMode = ref<"server" | "local" | "account">(
  (localStorage.getItem("svn-tool:llm-mode") as
    | "server"
    | "local"
    | "account") || "server",
);
const localLlm = ref(
  JSON.parse(
    localStorage.getItem("svn-tool:llm-local") ||
      '{"baseUrl":"","apiKey":"","model":""}',
  ),
);
const accountLlm = ref({ baseUrl: "", apiKey: "", model: "", configured: false });
const serverLlmAvailable = ref(false);

const clients = computed(() =>
  workspaces.value.filter((item) => item.kind === "client"),
);
const servers = computed(() =>
  workspaces.value.filter((item) => item.kind === "server"),
);
const fileTree = computed(() => buildFileTree(files.value));
const intentPageCount = computed(() =>
  Math.min(2, Math.max(1, Math.ceil(intentResults.value.length / 5))),
);
const pagedIntentResults = computed(() =>
  intentResults.value.slice((intentPage.value - 1) * 5, intentPage.value * 5),
);
const diffBlocks = computed(() => parseUnifiedDiff(diffText.value));
const historyDiffBlocks = computed(() => parseUnifiedDiff(historyDiff.value));
const historyFromLabel = computed(() => `r${compareFromRevision.value}`);
const historyToLabel = computed(() =>
  compareToRevision.value === "working"
    ? "当前文件"
    : `r${compareToRevision.value}`,
);
const treeRows = computed<TreeRow[]>(() => {
  const rows: TreeRow[] = [];
  const query = fileSearch.value.trim().toLowerCase();
  const visit = (nodes: TreeNode[], depth: number) => {
    for (const node of orderedNodes(nodes)) {
      if (
        query &&
        node.type === "file" &&
        !node.path.toLowerCase().includes(query)
      )
        continue;
      if (query && node.type === "folder" && !folderContains(node, query))
        continue;
      rows.push({ node, depth });
      if (node.type === "folder" && isFolderOpen(node.path))
        visit(node.children, depth + 1);
    }
  };
  visit(fileTree.value, 0);
  return rows;
});
const phase = computed(() => {
  const status = activeRelease.value?.status;
  if (!status || ["draft", "failed"].includes(status)) return 0;
  if (["client_editing", "client_ready"].includes(status)) return 1;
  if (["client_committed", "server_editing", "server_ready"].includes(status))
    return 2;
  if (["waiting_confirmation", "partial_failure"].includes(status)) return 3;
  return 4;
});
const unfinishedReleases = computed(() =>
  releases.value.filter(
    (item) => !["completed", "rolled_back"].includes(item.status),
  ),
);
const currentWorkspace = computed(() =>
  workspaces.value.find((item) => item.id === selectedWorkspaceId.value),
);

function buildFileTree(paths: string[]): TreeNode[] {
  const root: TreeNode[] = [];
  for (const path of paths) {
    const parts = path.split("/");
    let children = root;
    let currentPath = "";
    parts.forEach((part, index) => {
      currentPath = currentPath ? `${currentPath}/${part}` : part;
      const type = index === parts.length - 1 ? "file" : "folder";
      let node = children.find(
        (item) => item.name === part && item.type === type,
      );
      if (!node) {
        node = { name: part, path: currentPath, type, children: [] };
        children.push(node);
      }
      children = node.children;
    });
  }
  return root;
}

function orderedNodes(nodes: TreeNode[]) {
  return [...nodes].sort((left, right) => {
    if (left.type !== right.type) return left.type === "folder" ? -1 : 1;
    return left.name.localeCompare(right.name, "zh-CN", {
      numeric: true,
      sensitivity: "base",
    });
  });
}

function folderContains(node: TreeNode, query: string): boolean {
  return node.children.some(
    (child) =>
      (child.type === "file" && child.path.toLowerCase().includes(query)) ||
      (child.type === "folder" && folderContains(child, query)),
  );
}

function chatMessageId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

function loadChatMessages(): ChatMessage[] {
  try {
    const saved = JSON.parse(
      localStorage.getItem("svn-tool:document-chat-history") || "[]",
    );
    if (!Array.isArray(saved)) return [];
    return saved
      .filter(
        (item) =>
          item &&
          ["user", "assistant"].includes(item.role) &&
          typeof item.content === "string",
      )
      .slice(-40)
      .map((item) => ({
        ...item,
        id: typeof item.id === "string" ? item.id : chatMessageId(),
      }));
  } catch {
    return [];
  }
}

function persistChatMessages(messages: ChatMessage[]) {
  try {
    localStorage.setItem(
      "svn-tool:document-chat-history",
      JSON.stringify(messages.slice(-40)),
    );
  } catch {
    // 浏览器存储不可用时仍允许本次会话继续使用。
  }
}

function preferenceKey(name: string) {
  return `svn-tool:${name}:${selectedWorkspaceId.value}`;
}

function loadFilePreferences() {
  favorites.value = JSON.parse(
    localStorage.getItem("svn-tool:favorites") || "[]",
  );
  const legacy: string[] = JSON.parse(
    localStorage.getItem(preferenceKey("favorites")) || "[]",
  );
  for (const path of legacy) {
    if (
      !favorites.value.some(
        (item) =>
          item.workspaceId === selectedWorkspaceId.value && item.path === path,
      )
    ) {
      favorites.value.push({
        workspaceId: selectedWorkspaceId.value,
        path,
      });
    }
  }
  localStorage.setItem("svn-tool:favorites", JSON.stringify(favorites.value));
  expandedFolders.value = new Set();
}

function toggleFolder(path: string) {
  if (fileSearch.value.trim()) {
    const next = new Set(collapsedSearchFolders.value);
    if (next.has(path)) next.delete(path);
    else next.add(path);
    collapsedSearchFolders.value = next;
    return;
  }
  const next = new Set(expandedFolders.value);
  if (next.has(path)) next.delete(path);
  else next.add(path);
  expandedFolders.value = next;
}

function isFolderOpen(path: string) {
  return fileSearch.value.trim()
    ? !collapsedSearchFolders.value.has(path)
    : expandedFolders.value.has(path);
}

watch(fileSearch, () => {
  collapsedSearchFolders.value = new Set();
});

watch(chatMessages, persistChatMessages, { deep: true });

function toggleFavorite(path: string) {
  const exists = isFavorite(path);
  favorites.value = exists
    ? favorites.value.filter(
        (item) =>
          item.workspaceId !== selectedWorkspaceId.value || item.path !== path,
      )
    : [
        ...favorites.value,
        { workspaceId: selectedWorkspaceId.value, path },
      ];
  localStorage.setItem(
    "svn-tool:favorites",
    JSON.stringify(favorites.value),
  );
}

function isFavorite(path: string) {
  return favorites.value.some(
    (item) =>
      item.workspaceId === selectedWorkspaceId.value && item.path === path,
  );
}

function removeFavorite(favorite: Favorite) {
  favorites.value = favorites.value.filter(
    (item) =>
      item.workspaceId !== favorite.workspaceId || item.path !== favorite.path,
  );
  localStorage.setItem("svn-tool:favorites", JSON.stringify(favorites.value));
}

function favoriteWorkspaceName(favorite: Favorite) {
  return (
    workspaces.value.find((item) => item.id === favorite.workspaceId)?.name ||
    "配置"
  );
}

async function openFavorite(favorite: Favorite) {
  if (selectedWorkspaceId.value !== favorite.workspaceId) {
    await selectWorkspace(favorite.workspaceId);
  }
  await openFile(favorite.path);
}

async function run<T>(text: string, action: () => Promise<T>) {
  busy.value = true;
  busyText.value = text;
  error.value = "";
  try {
    return await action();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
    return undefined;
  } finally {
    busy.value = false;
    busyText.value = "";
  }
}

async function loadSvnCache(workspaceId: number | null = loginWorkspaceId.value) {
  try {
    const result = await api<{
      available: boolean;
      username: string;
      hasWorkspaces?: boolean;
      error?: string;
      workspaceId?: number;
    }>(
      workspaceId === null
        ? "/api/auth/svn-cache"
        : `/api/auth/svn-cache?workspaceId=${workspaceId}`,
    );
    cacheAvailable.value = result.available;
    cachedUsername.value = result.username;
    cacheError.value = result.error ?? "";
    hasWorkspaces.value = result.hasWorkspaces ?? result.available;
    if (result.workspaceId !== undefined) {
      loginWorkspaceId.value = result.workspaceId;
    }
    return result.available;
  } catch {
    cacheAvailable.value = false;
    cachedUsername.value = "";
    cacheError.value = "";
    hasWorkspaces.value = true;
    return false;
  }
}

async function completeWorkspaceBootstrap(added: Workspace[]) {
  if (!added.length) return;
  loginWorkspaceId.value = added[0].id;
  bootstrapNotice.value = `已保存 ${added.length} 个工作副本`;
  bootstrapWorkspacePath.value = "";
  for (const workspace of added) {
    if (await loadSvnCache(workspace.id)) {
      await loginWithCache();
      return;
    }
  }
  loginWorkspaceId.value = added[0].id;
  bootstrapNotice.value =
    `已保存 ${added.length} 个工作副本；可用 TortoiseSVN 获取凭据后重新检测`;
}

async function addBootstrapWorkspace() {
  const path = bootstrapWorkspacePath.value.trim();
  if (!path) return;
  const result = await run("正在验证工作副本…", () =>
    api<{ workspace: Workspace; workspaces?: Workspace[] }>(
      "/api/auth/bootstrap-workspace",
      {
      method: "POST",
      headers: { "X-SVN-Tool-Bootstrap": "1" },
      body: JSON.stringify({ path }),
      },
    ),
  );
  if (result) {
    await completeWorkspaceBootstrap(result.workspaces ?? [result.workspace]);
  }
}

async function pickBootstrapWorkspace() {
  const result = await run("正在打开目录选择窗口…", () =>
    api<{
      cancelled: boolean;
      workspace?: Workspace;
      workspaces?: Workspace[];
    }>(
      "/api/auth/bootstrap-workspace/pick",
      {
        method: "POST",
        headers: { "X-SVN-Tool-Bootstrap": "1" },
      },
    ),
  );
  if (result?.workspace) {
    await completeWorkspaceBootstrap(
      result.workspaces ?? [result.workspace],
    );
  }
}

async function openTortoiseCredentialSetup() {
  if (loginWorkspaceId.value === null) return;
  const result = await run("正在打开 TortoiseSVN…", () =>
    api(`/api/auth/bootstrap-workspace/${loginWorkspaceId.value}/tortoise-auth`, {
      method: "POST",
      headers: { "X-SVN-Tool-Bootstrap": "1" },
    }),
  );
  if (result) {
    tortoiseAuthOpened.value = true;
    bootstrapNotice.value =
      "请在 TortoiseSVN 中完成更新和认证，完成后点击“重新检测凭据”";
  }
}

async function retrySvnCache() {
  tortoiseAuthOpened.value = false;
  if (await loadSvnCache()) {
    await loginWithCache();
  } else {
    bootstrapNotice.value = "仍未检测到可用凭据，请确认 TortoiseSVN 更新已完成";
  }
}

async function submitLogin(payload: {
  username?: string;
  password?: string;
  workspace_id?: number;
}) {
  const result = await run("正在登录…", () =>
    api<{ user: User; csrfToken: string }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  );
  if (!result) return;
  user.value = result.user;
  setCsrfToken(result.csrfToken);
  await loadBase();
  await openDefaultWorkspace();
}

async function loginWithCache() {
  await submitLogin({
    ...(loginWorkspaceId.value === null
      ? {}
      : { workspace_id: loginWorkspaceId.value }),
  });
}

async function loginWithPassword() {
  await submitLogin({
    username: loginUsername.value.trim(),
    password: loginPassword.value,
    ...(loginWorkspaceId.value === null
      ? {}
      : { workspace_id: loginWorkspaceId.value }),
  });
}

async function logout() {
  await api("/api/auth/logout", { method: "POST" });
  sessionStorage.clear();
  user.value = null;
  activeRelease.value = null;
  await loadSvnCache();
}

async function loadBase() {
  const [workspaceResult, releaseResult, integrationResult] = await Promise.all([
    api<{ workspaces: Workspace[] }>("/api/workspaces"),
    api<{ releases: Release[] }>("/api/releases"),
    api<{ available: boolean }>("/api/integrations/tortoise"),
  ]);
  workspaces.value = workspaceResult.workspaces;
  releases.value = releaseResult.releases;
  tortoiseAvailable.value = integrationResult.available;
  if (!clientWorkspaceId.value && clients.value.length)
    clientWorkspaceId.value = clients.value[0].id;
  if (!serverWorkspaceId.value && servers.value.length) {
    serverWorkspaceId.value =
      servers.value.find((item) => /服务器|服务端/.test(item.name))?.id ??
      servers.value[0].id;
  }
  await loadIntentSettings();
}

async function loadIntentSettings() {
  const result = await api<{
    serverAvailable: boolean;
    chat?: { freeModel: string; advancedModel: string };
    account: {
      configured: boolean;
      baseUrl: string;
      model: string;
    };
  }>("/api/intent/settings");
  serverLlmAvailable.value = result.serverAvailable;
  chatFreeModel.value = result.chat?.freeModel || "DeepSeek-V4-Pro";
  chatAdvancedModel.value = result.chat?.advancedModel || "gpt-5.6-sol";
  accountLlm.value = {
    configured: result.account.configured,
    baseUrl: result.account.baseUrl,
    model: result.account.model,
    apiKey: "",
  };
}

function selectLlmMode(mode: "server" | "local" | "account") {
  llmMode.value = mode;
  localStorage.setItem("svn-tool:llm-mode", mode);
}

function saveLocalLlm() {
  localStorage.setItem("svn-tool:llm-local", JSON.stringify(localLlm.value));
  selectLlmMode("local");
  notice.value = "本机大模型配置已保存";
}

async function saveAccountLlm() {
  const result = await run("正在保存账号配置…", () =>
    api<{
      account: { configured: boolean; baseUrl: string; model: string };
    }>("/api/intent/settings", {
      method: "PUT",
      body: JSON.stringify({
        base_url: accountLlm.value.baseUrl,
        api_key: accountLlm.value.apiKey,
        model: accountLlm.value.model,
      }),
    }),
  );
  if (!result) return;
  accountLlm.value.configured = true;
  accountLlm.value.apiKey = "";
  selectLlmMode("account");
  notice.value = "账号大模型配置已加密保存";
}

async function searchIntent() {
  const query = intentQuery.value.trim();
  if (!query) return;
  const llm =
    llmMode.value === "local"
      ? {
          base_url: localLlm.value.baseUrl,
          api_key: localLlm.value.apiKey,
          model: localLlm.value.model,
        }
      : null;
  const result = await run("正在查找相关配置…", () =>
    api<{
      results: IntentResult[];
      meta: { source: string };
    }>("/api/intent-search", {
      method: "POST",
      body: JSON.stringify({
        query,
        llm_mode: llmMode.value,
        llm,
      }),
    }),
  );
  if (!result) return;
  intentResults.value = result.results;
  intentSource.value = result.meta.source;
  intentPage.value = 1;
}

async function openIntentResult(result: IntentResult) {
  highlightedIntentLine.value = null;
  if (selectedWorkspaceId.value !== result.workspaceId) {
    await selectWorkspace(result.workspaceId);
  }
  await openFile(result.path);
  editorMode.value = "text";
  highlightedIntentLine.value = result.line;
  await nextTick();
  const editor = codeEditor.value;
  if (!editor || result.line < 1) return;
  const lines = editor.value.split("\n");
  const start = lines.slice(0, result.line - 1).join("\n").length +
    (result.line > 1 ? 1 : 0);
  const end = start + (lines[result.line - 1]?.length || 0);
  editor.focus({ preventScroll: true });
  editor.setSelectionRange(start, end);
  const lineRatio = (result.line - 1) / Math.max(1, lines.length - 1);
  editor.scrollTop = Math.min(
    editor.scrollHeight - editor.clientHeight,
    Math.max(
      0,
      editor.scrollHeight * lineRatio - editor.clientHeight / 2,
    ),
  );
  editPanel.value?.scrollIntoView?.({ behavior: "auto", block: "center" });
}

function closeIntentResults() {
  intentResults.value = [];
  intentPage.value = 1;
}

async function labelIntentResult(
  result: IntentResult,
  label: "relevant" | "irrelevant",
) {
  const saved = await run("正在保存检索标注…", () =>
    api<{ label: "relevant" | "irrelevant" }>("/api/intent-feedback", {
      method: "POST",
      body: JSON.stringify({
        query: intentQuery.value.trim(),
        label,
        workspace_id: result.workspaceId,
        path: result.path,
        line: result.line,
        field: result.field,
        evidence: result.evidence,
        reason: result.reason,
        source: intentSource.value,
      }),
    }),
  );
  if (!saved) return;
  result.feedback = saved.label;
  notice.value =
    saved.label === "relevant"
      ? "已标注为有用，可供后续 RAG 优化使用"
      : "已标注为无关，可供后续 RAG 优化使用";
}

async function openDefaultWorkspace() {
  selectedWorkspaceId.value =
    clientWorkspaceId.value || serverWorkspaceId.value || workspaces.value[0]?.id || 0;
  if (selectedWorkspaceId.value) await loadWorkspace();
}

async function startRelease() {
  const note =
    releaseNote.value.trim() ||
    `配置更新 ${new Date().toLocaleString("zh-CN", { hour12: false })}`;
  const created = await run("正在创建并更新两侧配置…", async () => {
    const result = await api<{ release: Release }>("/api/releases", {
      method: "POST",
      body: JSON.stringify({
        title: `配置发布 ${new Date().toLocaleString("zh-CN", {
          hour12: false,
        })}`,
        description: note,
        client_workspace_id: clientWorkspaceId.value,
        server_workspace_id: serverWorkspaceId.value,
      }),
    });
    return api<{ release: Release }>(
      `/api/releases/${result.release.id}/prepare`,
      { method: "POST" },
    );
  });
  if (!created) return;
  releaseNote.value = note;
  activeRelease.value = created.release;
  selectedWorkspaceId.value = created.release.clientWorkspaceId;
  await loadWorkspace();
  notice.value = "更新完成。现在修改客户端配置。";
}

async function resumeRelease(release: Release) {
  activeRelease.value = release;
  releaseNote.value = release.description;
  selectedWorkspaceId.value =
    phase.value <= 1
      ? release.clientWorkspaceId
      : release.serverWorkspaceId;
  currentFile.value = null;
  await loadWorkspace();
}

function closeRelease() {
  activeRelease.value = null;
  currentFile.value = null;
  files.value = [];
  changes.value = [];
  diffText.value = "";
  releaseNote.value = "";
  loadBase();
}

async function loadWorkspace() {
  if (!selectedWorkspaceId.value) return;
  const [fileResult, statusResult] = await Promise.all([
    api<{ files: string[] }>(
      `/api/workspaces/${selectedWorkspaceId.value}/files`,
    ),
    api<WorkspaceStatus>(
      `/api/workspaces/${selectedWorkspaceId.value}/status`,
    ),
  ]);
  files.value = fileResult.files;
  loadFilePreferences();
  applyWorkspaceStatus(statusResult);
}

function applyWorkspaceStatus(status: WorkspaceStatus) {
  remoteHasUpdates.value = status.remote?.hasUpdates ?? false;
  applyWorkspaceChanges(status.files);
}

function applyWorkspaceChanges(nextChanges: Change[]) {
  changes.value = nextChanges;
  selectedPaths.value = changes.value
    .filter((item) => ["modified", "added"].includes(item.item))
    .map((item) => item.path);
}

function changeSignature(items: Change[]) {
  return items
    .map((item) => `${item.path}\0${item.item}\0${item.revision}`)
    .sort()
    .join("\n");
}

async function watchGeneratedChanges(
  workspaceId: number,
  baseline: string,
  pollId: number,
) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    await new Promise((resolve) => window.setTimeout(resolve, 1500));
    if (pollId !== generationPollId) return;
    try {
      const result = await api<WorkspaceStatus>(
        `/api/workspaces/${workspaceId}/status`,
      );
      if (selectedWorkspaceId.value === workspaceId) {
        applyWorkspaceStatus(result);
      }
      if (changeSignature(result.files) !== baseline) {
        notice.value = "版本文件已生成，待提交列表已自动刷新";
        return;
      }
    } catch {
      // 临时读取失败时继续轮询，避免影响版本生成器操作。
    }
  }
}

async function selectWorkspace(workspaceId: number) {
  selectedWorkspaceId.value = workspaceId;
  currentFile.value = null;
  diffText.value = "";
  await loadWorkspace();
}

async function updateCurrentWorkspace() {
  if (!selectedWorkspaceId.value) return;
  const updated = await run("正在更新当前目录…", () =>
    api<{ conflicts: string[] }>(
      `/api/workspaces/${selectedWorkspaceId.value}/update`,
      {
      method: "POST",
      },
    ),
  );
  if (!updated) return;
  await loadWorkspace();
  if (updated.conflicts.length) {
    error.value = `更新完成，但有 ${updated.conflicts.length} 个冲突，请先处理红色冲突项。`;
  } else {
    notice.value = `${currentWorkspace.value?.name ?? "当前目录"}已更新`;
  }
}

async function openConflictEditor(change: Change) {
  if (!tortoiseAvailable.value) {
    error.value = "未找到 TortoiseSVN，请安装后再处理冲突。";
    return;
  }
  const workspaceId = selectedWorkspaceId.value;
  const started = await run("正在打开冲突编辑器…", () =>
    api(`/api/workspaces/${workspaceId}/conflict-editor`, {
      method: "POST",
      body: JSON.stringify({ path: change.path }),
    }),
  );
  if (!started) return;
  notice.value = "已打开 TortoiseSVN，解决并标记完成后列表会自动刷新。";
  conflictPollId += 1;
  void watchConflictResolution(workspaceId, change.path, conflictPollId);
}

async function watchConflictResolution(
  workspaceId: number,
  path: string,
  pollId: number,
) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    await new Promise((resolve) => window.setTimeout(resolve, 1500));
    if (pollId !== conflictPollId) return;
    try {
      const result = await api<WorkspaceStatus>(
        `/api/workspaces/${workspaceId}/status`,
      );
      if (selectedWorkspaceId.value === workspaceId) {
        applyWorkspaceStatus(result);
      }
      if (!result.files.some((item) => item.path === path && item.item === "conflicted")) {
        notice.value = `${path} 的冲突已解决，待提交列表已刷新。`;
        return;
      }
    } catch {
      // 外部合并工具占用工作副本时，稍后继续检查。
    }
  }
}

async function openFile(path: string) {
  const result = await run("正在读取文件…", () =>
    api<FilePayload>(
      `/api/workspaces/${selectedWorkspaceId.value}/file?path=${encodeURIComponent(path)}`,
    ),
  );
  if (!result) {
    error.value = `已在目录中展示 ${path}，但它不是可在线编辑的文本配置。`;
    return;
  }
  currentFile.value = result;
  editorContent.value = result.content;
  editorMode.value = "text";
  templateFields.value = [];
}

function useChatPrompt(prompt: string) {
  chatQuestion.value = prompt;
  void sendChat();
}

function toggleChatQuality() {
  localStorage.setItem("svn-tool:chat-advanced", String(chatAdvanced.value));
}

function toggleChatScope() {
  localStorage.setItem(
    "svn-tool:chat-cross-document",
    String(chatCrossDocument.value),
  );
}

async function sendChat(questionOverride?: string) {
  const question = (questionOverride ?? chatQuestion.value).trim();
  if (!currentFile.value || !question || chatBusy.value) return;
  const current = currentFile.value;
  const workspaceId = selectedWorkspaceId.value;
  const history = chatMessages.value
    .filter((message) => !message.stopped)
    .slice(-6)
    .map((message) => ({
      role: message.role,
      content: chatHistoryContent(message.content),
    }));
  chatMessages.value.push({
    id: chatMessageId(),
    role: "user",
    content: question,
    workspaceId,
    path: current.path,
  });
  chatQuestion.value = "";
  chatBusy.value = true;
  const controller = new AbortController();
  chatAbortController = controller;
  try {
    const result = await api<{
      answer: string;
      citations: ChatCitation[];
      meta: { sourceCount: number; model: string; qualityMode: string };
    }>("/api/document-chat", {
      method: "POST",
      signal: controller.signal,
      body: JSON.stringify({
        workspace_id: workspaceId,
        path: current.path,
        sha256: current.sha256,
        question,
        history,
        quality_mode: chatAdvanced.value ? "advanced" : "free",
        scope: chatCrossDocument.value ? "cross_document" : "current",
      }),
    });
    chatMessages.value.push({
      id: chatMessageId(),
      role: "assistant",
      content: result.answer,
      citations: result.citations,
      sourceCount: result.meta.sourceCount,
      model: result.meta.model,
      workspaceId,
      path: current.path,
    });
  } catch (caught) {
    if (
      typeof caught === "object" &&
      caught !== null &&
      "name" in caught &&
      caught.name === "AbortError"
    ) {
      chatMessages.value.push({
        id: chatMessageId(),
        role: "assistant",
        content: "已停止本次回答。",
        workspaceId,
        path: current.path,
        stopped: true,
      });
    } else {
      error.value = caught instanceof Error ? caught.message : String(caught);
    }
  } finally {
    if (chatAbortController === controller) {
      chatAbortController = null;
      chatBusy.value = false;
    }
  }
}

function stopChat() {
  chatAbortController?.abort();
}

function findUserMessageIndex(index: number) {
  for (let current = index; current >= 0; current -= 1) {
    if (chatMessages.value[current]?.role === "user") return current;
  }
  return -1;
}

async function restoreMessageContext(message: ChatMessage) {
  if (!message.workspaceId || !message.path) return true;
  if (selectedWorkspaceId.value !== message.workspaceId) {
    await selectWorkspace(message.workspaceId);
  }
  if (currentFile.value?.path !== message.path) {
    await openFile(message.path);
  }
  return (
    selectedWorkspaceId.value === message.workspaceId &&
    currentFile.value?.path === message.path
  );
}

async function retryChatMessage(index: number) {
  if (chatBusy.value) return;
  const userIndex = findUserMessageIndex(index);
  if (userIndex < 0) return;
  const message = chatMessages.value[userIndex];
  if (!(await restoreMessageContext(message))) return;
  chatMessages.value = chatMessages.value.slice(0, userIndex);
  await sendChat(message.content);
}

async function editChatMessage(index: number) {
  if (chatBusy.value) return;
  const userIndex = findUserMessageIndex(index);
  if (userIndex < 0) return;
  const message = chatMessages.value[userIndex];
  if (!(await restoreMessageContext(message))) return;
  chatMessages.value = chatMessages.value.slice(0, userIndex);
  chatQuestion.value = message.content;
}

function clearChatHistory() {
  chatMessages.value = [];
}

async function openChatCitation(citation: ChatCitation) {
  showChat.value = false;
  await openIntentResult({
    workspaceId: citation.workspaceId,
    path: citation.path,
    field: "",
    line: citation.lineStart,
    evidence: "",
    reason: "",
    confidence: 1,
    verified: true,
  });
}

async function loadTemplate() {
  if (!currentFile.value) return;
  const result = await api<{ fields: { key: string; value: string }[] }>(
    `/api/workspaces/${selectedWorkspaceId.value}/template?path=${encodeURIComponent(currentFile.value.path)}`,
  );
  templateFields.value = result.fields;
  editorMode.value = "template";
}

async function saveFile() {
  if (!currentFile.value) return;
  const path = currentFile.value.path;
  const endpoint = `/api/workspaces/${selectedWorkspaceId.value}/${
    editorMode.value === "template" ? "template" : "file"
  }?path=${encodeURIComponent(path)}`;
  const body =
    editorMode.value === "template"
      ? {
          values: Object.fromEntries(
            templateFields.value.map((field) => [field.key, field.value]),
          ),
          sha256: currentFile.value.sha256,
          encoding: currentFile.value.encoding,
        }
      : {
          content: editorContent.value,
          sha256: currentFile.value.sha256,
          encoding: currentFile.value.encoding,
        };
  const saved = await run("正在保存…", () =>
    api(endpoint, { method: "PUT", body: JSON.stringify(body) }),
  );
  if (!saved) return;
  await openFile(path);
  await loadWorkspace();
  notice.value = `${path} 已保存`;
}

async function showDiff(path: string) {
  const result = await api<{ diff: string }>(
    `/api/workspaces/${selectedWorkspaceId.value}/diff?path=${encodeURIComponent(path)}`,
  );
  diffPath.value = path;
  diffText.value = result.diff || "没有文本差异";
}

function intralineSegments(
  oldText: string,
  newText: string,
): { oldSegments: DiffSegment[]; newSegments: DiffSegment[] } {
  let prefix = 0;
  const sharedLength = Math.min(oldText.length, newText.length);
  while (prefix < sharedLength && oldText[prefix] === newText[prefix]) {
    prefix += 1;
  }
  let suffix = 0;
  while (
    suffix < oldText.length - prefix &&
    suffix < newText.length - prefix &&
    oldText[oldText.length - suffix - 1] ===
      newText[newText.length - suffix - 1]
  ) {
    suffix += 1;
  }
  const segments = (text: string): DiffSegment[] =>
    [
      { text: text.slice(0, prefix), changed: false },
      {
        text: text.slice(prefix, suffix ? text.length - suffix : text.length),
        changed: true,
      },
      {
        text: suffix ? text.slice(text.length - suffix) : "",
        changed: false,
      },
    ].filter((segment) => segment.text);
  return {
    oldSegments: segments(oldText),
    newSegments: segments(newText),
  };
}

function parseUnifiedDiff(diff: string): DiffBlock[] {
  const blocks: DiffBlock[] = [];
  let block: DiffBlock | null = null;
  let oldNumber = 0;
  let newNumber = 0;
  let removed: { number: number; text: string }[] = [];
  let added: { number: number; text: string }[] = [];
  const flushChanges = () => {
    if (!block || (!removed.length && !added.length)) return;
    const count = Math.max(removed.length, added.length);
    for (let index = 0; index < count; index += 1) {
      const oldLine = removed[index];
      const newLine = added[index];
      const segments =
        oldLine && newLine
          ? intralineSegments(oldLine.text, newLine.text)
          : {
              oldSegments: oldLine
                ? [{ text: oldLine.text, changed: true }]
                : [],
              newSegments: newLine
                ? [{ text: newLine.text, changed: true }]
                : [],
            };
      block.rows.push({
        oldNumber: oldLine?.number ?? null,
        newNumber: newLine?.number ?? null,
        oldText: oldLine?.text ?? "",
        newText: newLine?.text ?? "",
        oldSegments: segments.oldSegments,
        newSegments: segments.newSegments,
        oldKind: oldLine ? "removed" : "empty",
        newKind: newLine ? "added" : "empty",
      });
    }
    removed = [];
    added = [];
  };
  for (const line of diff.split(/\r?\n/)) {
    const hunk = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/);
    if (hunk) {
      flushChanges();
      oldNumber = Number(hunk[1]);
      newNumber = Number(hunk[2]);
      block = { header: line, rows: [] };
      blocks.push(block);
      continue;
    }
    if (!block || !line || line.startsWith("\\ No newline")) continue;
    if (line.startsWith("-")) {
      removed.push({ number: oldNumber, text: line.slice(1) });
      oldNumber += 1;
      continue;
    }
    if (line.startsWith("+")) {
      added.push({ number: newNumber, text: line.slice(1) });
      newNumber += 1;
      continue;
    }
    flushChanges();
    const text = line.startsWith(" ") ? line.slice(1) : line;
    block.rows.push({
      oldNumber,
      newNumber,
      oldText: text,
      newText: text,
      oldSegments: [{ text, changed: false }],
      newSegments: [{ text, changed: false }],
      oldKind: "context",
      newKind: "context",
    });
    oldNumber += 1;
    newNumber += 1;
  }
  flushChanges();
  return blocks;
}

async function loadHistory() {
  if (!currentFile.value) return;
  const result = await run("正在读取历史版本…", () =>
    api<{ history: HistoryEntry[] }>(
      `/api/workspaces/${selectedWorkspaceId.value}/history?path=${encodeURIComponent(currentFile.value!.path)}`,
    ),
  );
  if (!result) return;
  historyEntries.value = result.history;
  historyRevision.value = result.history[0]?.revision || "";
  compareFromRevision.value = result.history[0]?.revision || "";
  compareToRevision.value = "working";
  historyContent.value = "";
  historyDiff.value = "";
  showHistory.value = true;
  if (historyRevision.value) await previewHistoryRevision();
}

async function previewHistoryRevision() {
  if (!currentFile.value || !historyRevision.value) return;
  const result = await api<FilePayload>(
    `/api/workspaces/${selectedWorkspaceId.value}/file-at-revision?path=${encodeURIComponent(currentFile.value.path)}&revision=${historyRevision.value}`,
  );
  historyContent.value = result.content;
}

async function compareHistory() {
  if (!currentFile.value || !compareFromRevision.value) return;
  const result = await api<{ diff: string }>(
    `/api/workspaces/${selectedWorkspaceId.value}/diff-revisions?path=${encodeURIComponent(currentFile.value.path)}&from_revision=${compareFromRevision.value}&to_revision=${compareToRevision.value}`,
  );
  historyDiff.value = result.diff || "两个版本内容相同";
}

async function restoreHistoryRevision() {
  if (!currentFile.value || !historyRevision.value) return;
  if (
    !window.confirm(
      `把 ${currentFile.value.path} 恢复为 r${historyRevision.value}？\n\n这只会生成本地修改，不会自动提交 SVN。`,
    )
  )
    return;
  const restored = await run("正在恢复历史版本…", () =>
    api<{ file: FilePayload }>(
      `/api/workspaces/${selectedWorkspaceId.value}/restore`,
      {
        method: "POST",
        body: JSON.stringify({
          path: currentFile.value!.path,
          revision: historyRevision.value,
          sha256: currentFile.value!.sha256,
        }),
      },
    ),
  );
  if (!restored) return;
  currentFile.value = restored.file;
  editorContent.value = restored.file.content;
  showHistory.value = false;
  await loadWorkspace();
  notice.value = `已恢复到 r${historyRevision.value}，请检查本地修改后再提交`;
}

async function generateVersion() {
  error.value = "";
  const workspaceId = selectedWorkspaceId.value;
  const baseline = changeSignature(changes.value);
  try {
    await api(`/api/workspaces/${selectedWorkspaceId.value}/generate-version`, {
      method: "POST",
    });
    notice.value = "版本生成器已打开并默认全选，生成后会自动刷新待提交列表";
    generationPollId += 1;
    void watchGeneratedChanges(workspaceId, baseline, generationPollId);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  }
}

async function commitCurrent() {
  commitFeedback.value = "";
  if (!selectedPaths.value.length) {
    error.value = "当前没有勾选可提交的修改。";
    return;
  }
  const label = currentWorkspace.value?.name ?? "当前目录";
  const list = selectedPaths.value.map((path) => `• ${path}`).join("\n");
  if (!window.confirm(`即将提交${label}：\n\n${list}\n\n确认继续？`)) return;
  const message =
    releaseNote.value.trim() ||
    `配置更新 ${new Date().toLocaleString("zh-CN", { hour12: false })}`;
  const result = await run(`正在同步并提交${label}…`, () =>
    api(`/api/workspaces/${selectedWorkspaceId.value}/commit`, {
      method: "POST",
      body: JSON.stringify({ paths: selectedPaths.value, message }),
    }),
  );
  if (!result) return;
  currentFile.value = null;
  diffText.value = "";
  changes.value = [];
  selectedPaths.value = [];
  releaseNote.value = "";
  commitFeedback.value = `${label}提交成功`;
  await loadWorkspace();
  notice.value = `${label}提交成功，待提交列表已清空`;
}

async function confirmRelease(succeeded: boolean) {
  if (!activeRelease.value) return;
  const result = await run("正在记录结果…", () =>
    api<{ release: Release }>(
      `/api/releases/${activeRelease.value!.id}/confirm`,
      {
        method: "POST",
        body: JSON.stringify({
          succeeded,
          reason: succeeded ? "已确认飞书发布成功" : "飞书提示发布失败",
        }),
      },
    ),
  );
  if (!result) return;
  activeRelease.value = result.release;
  await loadBase();
}

async function retryRelease() {
  if (!activeRelease.value) return;
  const result = await run("正在恢复未完成步骤…", () =>
    api<{ release: Release }>(
      `/api/releases/${activeRelease.value!.id}/retry`,
      { method: "POST" },
    ),
  );
  if (result) await resumeRelease(result.release);
}

async function scanWorkspaces() {
  await run("正在扫描本地磁盘…", () =>
    api("/api/workspaces/scan", { method: "POST" }),
  );
  await loadBase();
  notice.value = "工作副本已刷新";
}

async function addWorkspace() {
  const path = manualWorkspacePath.value.trim();
  if (!path) return;
  const added = await run("正在添加工作副本…", () =>
    api<{ workspace: Workspace }>("/api/workspaces", {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  );
  if (!added) return;
  manualWorkspacePath.value = "";
  await loadBase();
  notice.value = `${added.workspace.name} 已保存，后续启动会自动加载`;
}

async function removeWorkspace(workspace: Workspace) {
  const wasSelected = selectedWorkspaceId.value === workspace.id;
  const removed = await run("正在移除工作副本…", () =>
    api<{ removed: boolean }>(`/api/workspaces/${workspace.id}`, {
      method: "DELETE",
    }),
  );
  if (!removed) return;
  if (wasSelected) {
    selectedWorkspaceId.value = 0;
    currentFile.value = null;
    clientWorkspaceId.value = 0;
    serverWorkspaceId.value = 0;
  }
  await loadBase();
  if (wasSelected) await openDefaultWorkspace();
  notice.value = `${workspace.name} 已从本机列表移除`;
}

async function classify(workspace: Workspace, kind: Workspace["kind"]) {
  await api(`/api/workspaces/${workspace.id}`, {
    method: "PATCH",
    body: JSON.stringify({ name: workspace.name, kind }),
  });
  await loadBase();
}

onMounted(async () => {
  try {
    const result = await api<{ user: User }>("/api/auth/me");
    user.value = result.user;
    await loadBase();
    await openDefaultWorkspace();
  } catch {
    user.value = null;
    await loadSvnCache();
  }
});
</script>

<template>
  <main v-if="!user" class="login-page">
    <form class="login-card" @submit.prevent="loginWithPassword">
      <div class="brand-mark">SVN</div>
      <h1>配置发布工具</h1>
      <section class="login-method login-bootstrap">
        <strong>工作副本目录</strong>
        <small v-if="!hasWorkspaces">
          自动扫描未找到工作副本，请在登录前选择一个有效的 SVN 工作副本根目录。
        </small>
        <small v-else>
          登录前可以继续补充其他 SVN 工作副本，验证后会保存到本机。
        </small>
        <input
          v-model="bootstrapWorkspacePath"
          placeholder="输入完整路径，例如 C:\work\客户端"
          @keydown.enter.prevent="addBootstrapWorkspace"
        />
        <div class="login-bootstrap-actions">
          <button
            type="button"
            class="secondary"
            :disabled="busy"
            @click="pickBootstrapWorkspace"
          >浏览选择目录</button>
          <button
            type="button"
            class="primary"
            :disabled="busy || !bootstrapWorkspacePath.trim()"
            @click="addBootstrapWorkspace"
          >添加并继续</button>
        </div>
        <small v-if="bootstrapNotice" class="bootstrap-success">
          {{ bootstrapNotice }}
        </small>
      </section>
      <section class="login-method">
        <strong>自动识别</strong>
        <div v-if="cacheAvailable" class="account-line">
          <span>本机 SVN 账号</span>
          <strong>{{ cachedUsername }}</strong>
        </div>
        <small v-else-if="hasWorkspaces">
          {{ cacheError
            ? `SVN 自动识别失败：${cacheError}`
            : "未找到 SVN 凭据，请先用 TortoiseSVN 更新所选工作副本并保存认证。" }}
        </small>
        <small v-else>请先在上方选择工作副本。</small>
        <button
          type="button"
          class="primary large"
          :disabled="!cacheAvailable || busy"
          @click="loginWithCache"
        >
          {{ busy ? busyText : "自动识别登录" }}
        </button>
        <div
          v-if="!cacheAvailable && hasWorkspaces && loginWorkspaceId !== null"
          class="login-bootstrap-actions"
        >
          <button
            type="button"
            class="secondary"
            :disabled="busy || tortoiseAuthOpened"
            @click="openTortoiseCredentialSetup"
          >用 TortoiseSVN 获取凭据</button>
          <button
            type="button"
            class="secondary"
            :disabled="busy"
            @click="retrySvnCache"
          >重新检测凭据</button>
        </div>
      </section>
      <div class="login-divider"><span>或</span></div>
      <section class="login-method">
        <strong>账号密码登录</strong>
        <small>登录时不联网校验，更新或提交时由 SVN 服务器验证。</small>
        <input
          v-model="loginUsername"
          autocomplete="username"
          placeholder="SVN 账号（名字缩写）"
          required
        />
        <input
          v-model="loginPassword"
          type="password"
          autocomplete="current-password"
          placeholder="SVN 密码（通常为电脑密码）"
          required
        />
        <button class="secondary large" :disabled="busy">
          {{ busy ? busyText : "账号密码登录" }}
        </button>
      </section>
      <div v-if="error" class="error-text">
        {{ error }}
      </div>
    </form>
  </main>

  <div v-else class="page">
    <header class="topbar">
      <div>
        <strong class="logo">SVN 配置发布</strong>
        <span class="account">{{ user.username }}</span>
      </div>
      <div class="top-actions">
        <button class="link-button" @click="showSettings = !showSettings">
          {{ showSettings ? "收起设置" : "工作副本设置" }}
        </button>
        <button class="link-button" @click="logout">退出</button>
      </div>
    </header>

    <main class="main">
      <div v-if="busy" class="busy-bar">
        <span class="spinner"></span>{{ busyText }}
      </div>
      <div v-if="error" class="alert error-alert" @click="error = ''">
        {{ error }}
      </div>
      <div v-if="notice" class="alert success-alert" @click="notice = ''">
        {{ notice }}
      </div>

      <section v-if="showSettings" class="settings-panel">
        <div class="section-title">
          <div><h2>工作副本设置</h2><p>添加一次后会保存在本机，后续自动加载。</p></div>
          <button @click="scanWorkspaces">重新扫描本地磁盘</button>
        </div>
        <form class="workspace-add" @submit.prevent="addWorkspace">
          <input
            v-model="manualWorkspacePath"
            placeholder="输入 SVN 工作副本完整路径，例如 D:\work\客户端"
          />
          <button class="primary" :disabled="!manualWorkspacePath.trim()">
            添加目录
          </button>
        </form>
        <div class="workspace-grid">
          <article v-for="workspace in workspaces" :key="workspace.id">
            <strong>{{ workspace.name }}</strong>
            <code>{{ workspace.path }}</code>
            <div class="workspace-actions">
              <select
                :value="workspace.kind"
                @change="classify(workspace, ($event.target as HTMLSelectElement).value as Workspace['kind'])"
              >
                <option value="client">客户端</option>
                <option value="server">服务器</option>
                <option value="other">其他</option>
              </select>
              <button @click="removeWorkspace(workspace)">移除</button>
            </div>
          </article>
        </div>
        <div class="llm-settings">
          <div class="section-title">
            <div><h2>意图搜索模型</h2><p>默认使用服务器统一配置，也可以使用自己的中转站 API。</p></div>
          </div>
          <div class="llm-modes">
            <button
              :class="{ active: llmMode === 'server' }"
              @click="selectLlmMode('server')"
            >服务器默认{{ serverLlmAvailable ? "" : "（未配置）" }}</button>
            <button
              :class="{ active: llmMode === 'local' }"
              @click="selectLlmMode('local')"
            >本机保存</button>
            <button
              :class="{ active: llmMode === 'account' }"
              @click="selectLlmMode('account')"
            >账号保存{{ accountLlm.configured ? "（已配置）" : "" }}</button>
          </div>
          <div v-if="llmMode === 'local'" class="llm-fields">
            <input v-model="localLlm.baseUrl" placeholder="中转站 API 地址" />
            <input v-model="localLlm.apiKey" type="password" placeholder="API Key" />
            <input v-model="localLlm.model" placeholder="模型名称" />
            <button @click="saveLocalLlm">保存到本机</button>
          </div>
          <div v-if="llmMode === 'account'" class="llm-fields">
            <input v-model="accountLlm.baseUrl" placeholder="中转站 API 地址" />
            <input v-model="accountLlm.apiKey" type="password" placeholder="API Key" />
            <input v-model="accountLlm.model" placeholder="模型名称" />
            <button @click="saveAccountLlm">加密保存到账号</button>
          </div>
        </div>
      </section>

      <section class="intent-search">
        <div class="intent-input">
          <input
            v-model="intentQuery"
            placeholder="描述你想改什么，例如：royal 大厅每周每日返利游戏列表的排除控制"
            @keyup.enter="searchIntent"
          />
          <button class="primary" :disabled="busy" @click="searchIntent">
            查找配置
          </button>
        </div>
        <div v-if="intentResults.length" class="intent-results">
          <header class="intent-results-header">
            <span>检索结果 <small>可选标注，用于后续 RAG 优化</small></span>
            <button title="关闭结果" @click="closeIntentResults">×</button>
          </header>
          <article
            v-for="result in pagedIntentResults"
            :key="`${result.workspaceId}-${result.path}-${result.line}`"
            class="intent-result-item"
          >
            <button class="intent-result-open" @click="openIntentResult(result)">
              <span>
                <strong>{{ result.field || result.path.split("/").at(-1) }}</strong>
                <small>{{ result.path }}:{{ result.line }}</small>
              </span>
              <code>{{ result.evidence }}</code>
              <p>{{ result.reason }}</p>
              <div class="intent-result-meta">
                <strong class="intent-workspace-badge">
                  {{ favoriteWorkspaceName({ workspaceId: result.workspaceId, path: result.path }) }}
                </strong>
                <b>{{ Math.round(result.confidence * 100) }}%</b>
              </div>
            </button>
            <div class="intent-feedback">
              <button
                :class="{ active: result.feedback === 'relevant' }"
                @click="labelIntentResult(result, 'relevant')"
              >✓ 有用</button>
              <button
                :class="{ active: result.feedback === 'irrelevant' }"
                @click="labelIntentResult(result, 'irrelevant')"
              >× 无关</button>
            </div>
          </article>
          <nav v-if="intentPageCount > 1" class="intent-pagination">
            <button
              v-for="page in intentPageCount"
              :key="page"
              :class="{ active: intentPage === page }"
              @click="intentPage = page"
            >{{ page }}</button>
          </nav>
          <small class="intent-source">结果来源：{{ intentSource === "llm" ? "模型分析并经文件验证" : "本地文件搜索" }}</small>
        </div>
      </section>

      <nav class="workspace-tabs">
        <button
          v-for="workspace in workspaces"
          :key="workspace.id"
          :class="{ active: selectedWorkspaceId === workspace.id }"
          @click="selectWorkspace(workspace.id)"
        >
          <strong>{{ workspace.name }}</strong>
          <small>{{ workspace.path }}</small>
        </button>
      </nav>

      <section v-if="currentWorkspace" class="work-area">
        <div class="phase-banner">
          <div>
            <h2>{{ currentWorkspace.name }}</h2>
            <p>{{ currentWorkspace.path }}</p>
          </div>
          <div class="directory-actions">
            <button
              class="update-directory-button"
              :class="{ 'has-remote-updates': remoteHasUpdates }"
              @click="updateCurrentWorkspace"
            >更新目录</button>
            <button
              v-if="currentWorkspace.kind === 'client'"
              class="secondary"
              @click="generateVersion"
            >生成版本文件</button>
            <button @click="loadWorkspace">刷新</button>
          </div>
        </div>

        <div class="editor-layout">
          <aside class="file-panel">
            <div class="panel-title">
              <span>配置目录</span><small>{{ files.length }} 个文件</small>
            </div>
            <div class="file-view-tabs">
              <button
                :class="{ active: fileView === 'favorites' }"
                @click="fileView = 'favorites'"
              >
                收藏 <small>{{ favorites.length }}</small>
              </button>
              <button
                :class="{ active: fileView === 'all' }"
                @click="fileView = 'all'"
              >
                全部 <small>{{ files.length }}</small>
              </button>
            </div>
            <input v-model="fileSearch" placeholder="搜索所有文件…" />
            <div class="file-scroll">
              <div v-if="fileView === 'favorites'" class="favorite-list">
                <div
                  v-for="favorite in favorites"
                  :key="`favorite-${favorite.workspaceId}-${favorite.path}`"
                  class="favorite-row"
                  :class="{
                    selected:
                      selectedWorkspaceId === favorite.workspaceId &&
                      currentFile?.path === favorite.path,
                  }"
                >
                  <button
                    class="favorite-star"
                    title="取消收藏"
                    @click="removeFavorite(favorite)"
                  >★</button>
                  <button class="favorite-name" @click="openFavorite(favorite)">
                    <span>📄</span>
                    <span>{{ favorite.path.split("/").at(-1) }}</span>
                    <small>{{ favoriteWorkspaceName(favorite) }}</small>
                  </button>
                </div>
                <div v-if="!favorites.length" class="no-favorites">
                  点击文件右侧的星标收藏常用文件
                </div>
              </div>
              <div v-else class="tree-group">
                <div
                  v-for="row in treeRows"
                  :key="row.node.path"
                  class="tree-row"
                  :class="{ selected: currentFile?.path === row.node.path }"
                  :style="{ paddingLeft: `${8 + row.depth * 16}px` }"
                >
                  <button
                    v-if="row.node.type === 'file'"
                    class="tree-favorite"
                    :title="isFavorite(row.node.path) ? '取消收藏' : '收藏'"
                    @click="toggleFavorite(row.node.path)"
                  >{{ isFavorite(row.node.path) ? "★" : "☆" }}</button>
                  <button
                    v-if="row.node.type === 'folder'"
                    class="tree-name"
                    @click="toggleFolder(row.node.path)"
                  >
                    <span>{{ isFolderOpen(row.node.path) ? "▾" : "▸" }}</span>
                    <span>📁</span>
                    <span>{{ row.node.name }}</span>
                  </button>
                  <button v-else class="tree-name" @click="openFile(row.node.path)">
                    <span class="tree-spacer"></span>
                    <span>📄</span>
                    <span>{{ row.node.name }}</span>
                  </button>
                </div>
              </div>
            </div>
          </aside>

          <section ref="editPanel" class="edit-panel">
            <template v-if="currentFile">
              <div class="edit-toolbar">
                <strong>{{ currentFile.path }}</strong>
                <div>
                  <button
                    v-if="currentFile.template"
                    :class="{ selected: editorMode === 'template' }"
                    @click="loadTemplate"
                  >表单编辑</button>
                  <button
                    :class="{ selected: editorMode === 'text' }"
                    @click="editorMode = 'text'"
                  >文本编辑</button>
                  <button @click="loadHistory">历史版本</button>
                  <button class="primary" @click="saveFile">保存修改</button>
                </div>
              </div>
              <textarea
                v-if="editorMode === 'text'"
                ref="codeEditor"
                v-model="editorContent"
                class="code-editor"
                :class="{ 'intent-line-highlight': highlightedIntentLine !== null }"
                spellcheck="false"
                @input="highlightedIntentLine = null"
              ></textarea>
              <div v-else class="template-editor">
                <label v-for="field in templateFields" :key="field.key">
                  <span>{{ field.key }}</span><input v-model="field.value" />
                </label>
              </div>
            </template>
            <div v-else class="empty-state">← 从左边选择要修改的配置文件</div>
          </section>

          <aside class="change-panel">
            <div class="panel-title">
              <span class="pending-title">
                待提交<i v-if="changes.length" class="pending-dot"></i>
              </span>
              <b :class="{ pending: changes.length }">{{ changes.length }}</b>
            </div>
            <div v-if="!changes.length" class="no-change">当前没有本地修改。</div>
            <div
              v-for="change in changes"
              :key="change.path"
              class="change-row"
              :class="{ 'conflict-row': change.item === 'conflicted' }"
            >
              <input
                v-model="selectedPaths"
                type="checkbox"
                :value="change.path"
                :disabled="change.item === 'conflicted'"
              />
              <button @click="showDiff(change.path)">{{ change.path }}</button>
              <small>{{ change.item === "conflicted" ? "冲突" : change.item }}</small>
              <div v-if="change.item === 'conflicted'" class="conflict-details">
                <span v-if="change.artifacts?.length">
                  {{ change.artifacts.length }} 个冲突辅助文件已隐藏
                </span>
                <button class="danger-button" @click="openConflictEditor(change)">
                  处理冲突
                </button>
              </div>
            </div>
            <section v-if="diffText" class="diff-viewer">
              <header>
                <strong>{{ diffPath }}</strong>
                <span><i class="removed"></i>删除</span>
                <span><i class="added"></i>新增</span>
                <button @click="diffText = ''; diffPath = ''">关闭</button>
              </header>
              <div v-if="diffBlocks.length" class="diff-blocks">
                <article v-for="block in diffBlocks" :key="block.header" class="diff-block">
                  <div class="diff-hunk">{{ block.header }}</div>
                  <div class="diff-column-heads">
                    <span>原版本</span><span>工作副本</span>
                  </div>
                  <div v-for="(row, index) in block.rows" :key="index" class="diff-row">
                    <div :class="['diff-cell', row.oldKind]">
                      <b>{{ row.oldNumber ?? "" }}</b>
                      <code><span
                        v-for="(segment, segmentIndex) in row.oldSegments"
                        :key="segmentIndex"
                        :class="{ 'diff-segment-changed': segment.changed }"
                      >{{ segment.text }}</span></code>
                    </div>
                    <div :class="['diff-cell', row.newKind]">
                      <b>{{ row.newNumber ?? "" }}</b>
                      <code><span
                        v-for="(segment, segmentIndex) in row.newSegments"
                        :key="segmentIndex"
                        :class="{ 'diff-segment-changed': segment.changed }"
                      >{{ segment.text }}</span></code>
                    </div>
                  </div>
                </article>
              </div>
              <pre v-else class="diff">{{ diffText }}</pre>
            </section>
          </aside>
        </div>

        <div class="bottom-action free-actions">
          <span v-if="commitFeedback" class="commit-feedback">
            ✓ {{ commitFeedback }}
          </span>
          <input
            v-model="releaseNote"
            placeholder="提交说明（不填则自动使用当前时间）"
          />
          <button
            class="primary large"
            :disabled="!selectedPaths.length"
            @click="commitCurrent"
          >提交勾选的修改</button>
        </div>
      </section>

      <button
        class="chat-launcher"
        :disabled="!currentFile"
        @click="showChat = !showChat"
      >
        {{ showChat ? "收起助手" : "文档助手" }}
      </button>
      <aside v-if="showChat && currentFile" class="chat-panel">
        <header>
          <div>
            <strong>
              文档助手
              <em>{{ chatAdvanced ? chatAdvancedModel : chatFreeModel }}</em>
            </strong>
            <small>{{ currentFile.path }}</small>
          </div>
          <span class="chat-header-actions">
            <button v-if="chatMessages.length" @click="clearChatHistory">清空</button>
            <button @click="showChat = false">×</button>
          </span>
        </header>
        <label class="chat-quality-toggle">
          <span>
            <strong>高级模型</strong>
            <small>免费模型效果不佳时手动开启</small>
          </span>
          <input
            v-model="chatAdvanced"
            type="checkbox"
            @change="toggleChatQuality"
          />
        </label>
        <label class="chat-quality-toggle chat-scope-toggle">
          <span>
            <strong>跨文档提问</strong>
            <small>从其他配置文件召回并验证相关内容</small>
          </span>
          <input
            v-model="chatCrossDocument"
            type="checkbox"
            @change="toggleChatScope"
          />
        </label>
        <div class="chat-shortcuts">
          <button @click="useChatPrompt('解释当前配置文件的主要字段')">解释字段</button>
          <button @click="useChatPrompt('针对当前配置给出修改建议，不要直接修改文件')">修改建议</button>
          <button @click="useChatPrompt('检查当前配置可能存在的风险')">检查风险</button>
          <button @click="useChatPrompt('查找与当前配置相关的其他配置')">关联配置</button>
        </div>
        <div class="chat-messages">
          <div v-if="!chatMessages.length" class="chat-empty">
            可以针对当前文件或跨文档提问。助手只提供建议，不会修改或提交文件。
          </div>
          <article
            v-for="(message, index) in chatMessages"
            :key="message.id"
            :class="['chat-message', message.role]"
          >
            <small>
              {{ message.role === "user" ? "你" : "助手" }}
              <b v-if="message.model">{{ message.model }}</b>
              <span v-if="message.path">{{ message.path }}</span>
            </small>
            <p>{{ message.content }}</p>
            <div class="chat-message-actions">
              <button
                v-if="message.role === 'user'"
                :disabled="chatBusy"
                @click="editChatMessage(index)"
              >修改</button>
              <button
                :disabled="chatBusy"
                @click="retryChatMessage(index)"
              >重试</button>
            </div>
            <div v-if="message.citations?.length" class="chat-citations">
              <button
                v-for="citation in message.citations"
                :key="citation.sourceId"
                @click="openChatCitation(citation)"
              >
                <strong>{{ citation.workspaceName }}</strong>
                <span>{{ citation.path }}:{{ citation.lineStart }}-{{ citation.lineEnd }}</span>
                <code>{{ citation.excerpt }}</code>
              </button>
              <small>本次参考 {{ message.sourceCount }} 个已验证片段</small>
            </div>
          </article>
          <div v-if="chatBusy" class="chat-thinking">正在阅读配置并组织建议…</div>
        </div>
        <footer>
          <textarea
            v-model="chatQuestion"
            rows="2"
            :placeholder="chatCrossDocument ? '跨文档提问…' : '针对当前文件提问…'"
            @keydown.ctrl.enter.prevent="sendChat()"
          ></textarea>
          <button
            v-if="chatBusy"
            class="danger-button"
            @click="stopChat"
          >停止</button>
          <button
            v-else
            class="primary"
            :disabled="!chatQuestion.trim()"
            @click="sendChat()"
          >发送</button>
        </footer>
      </aside>

      <div v-if="showHistory && currentFile" class="modal-backdrop" @click.self="showHistory = false">
        <section class="history-dialog">
          <header>
            <div>
              <h2>历史版本</h2>
              <code>{{ currentFile.path }}</code>
            </div>
            <button @click="showHistory = false">关闭</button>
          </header>
          <div class="history-body">
            <aside class="history-list">
              <button
                v-for="entry in historyEntries"
                :key="entry.revision"
                :class="{ active: historyRevision === entry.revision }"
                @click="historyRevision = entry.revision; previewHistoryRevision()"
              >
                <strong>r{{ entry.revision }}</strong>
                <span>{{ entry.author || "未知用户" }}</span>
                <small>{{ entry.date.replace("T", " ").slice(0, 19) }}</small>
                <p>{{ entry.message || "无提交说明" }}</p>
              </button>
            </aside>
            <div class="history-preview">
              <div class="history-compare">
                <select v-model="compareFromRevision">
                  <option
                    v-for="entry in historyEntries"
                    :key="`from-${entry.revision}`"
                    :value="entry.revision"
                  >r{{ entry.revision }}</option>
                </select>
                <span>对比</span>
                <select v-model="compareToRevision">
                  <option value="working">当前文件</option>
                  <option
                    v-for="entry in historyEntries"
                    :key="`to-${entry.revision}`"
                    :value="entry.revision"
                  >r{{ entry.revision }}</option>
                </select>
                <button @click="compareHistory">查看差异</button>
              </div>
              <section v-if="historyDiffBlocks.length" class="history-split-diff">
                <header>
                  <strong>{{ historyFromLabel }} 与 {{ historyToLabel }}</strong>
                  <span><i class="removed"></i>旧版本删除/替换</span>
                  <span><i class="added"></i>新版本新增/替换</span>
                </header>
                <div class="diff-blocks">
                  <article
                    v-for="block in historyDiffBlocks"
                    :key="block.header"
                    class="diff-block"
                  >
                    <div class="diff-hunk">{{ block.header }}</div>
                    <div class="diff-column-heads">
                      <span>{{ historyFromLabel }}（旧版本）</span>
                      <span>{{ historyToLabel }}（新版本）</span>
                    </div>
                    <div
                      v-for="(row, index) in block.rows"
                      :key="index"
                      class="diff-row"
                    >
                      <div :class="['diff-cell', row.oldKind]">
                        <b>{{ row.oldNumber ?? "" }}</b>
                        <code><span
                          v-for="(segment, segmentIndex) in row.oldSegments"
                          :key="segmentIndex"
                          :class="{ 'diff-segment-changed': segment.changed }"
                        >{{ segment.text }}</span></code>
                      </div>
                      <div :class="['diff-cell', row.newKind]">
                        <b>{{ row.newNumber ?? "" }}</b>
                        <code><span
                          v-for="(segment, segmentIndex) in row.newSegments"
                          :key="segmentIndex"
                          :class="{ 'diff-segment-changed': segment.changed }"
                        >{{ segment.text }}</span></code>
                      </div>
                    </div>
                  </article>
                </div>
              </section>
              <pre v-else-if="historyDiff" class="history-code diff">{{ historyDiff }}</pre>
              <pre v-else class="history-code">{{ historyContent }}</pre>
              <footer>
                <span>恢复后只产生本地修改，不会自动提交。</span>
                <button class="danger-button" @click="restoreHistoryRevision">
                  恢复到 r{{ historyRevision }}
                </button>
              </footer>
            </div>
          </div>
        </section>
      </div>
    </main>
  </div>
</template>
