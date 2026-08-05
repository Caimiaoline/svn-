const state = {
  currentFile: null,
  originalContent: "",
  files: [],
  changes: [],
  selectedChanges: new Set(),
};

const elements = {
  repositoryInfo: document.querySelector("#repositoryInfo"),
  connectionState: document.querySelector("#connectionState"),
  settingsButton: document.querySelector("#settingsButton"),
  updateButton: document.querySelector("#updateButton"),
  fileSearch: document.querySelector("#fileSearch"),
  fileList: document.querySelector("#fileList"),
  fileCount: document.querySelector("#fileCount"),
  editorTitle: document.querySelector("#editorTitle"),
  editorMeta: document.querySelector("#editorMeta"),
  editor: document.querySelector("#editor"),
  saveButton: document.querySelector("#saveButton"),
  refreshStatusButton: document.querySelector("#refreshStatusButton"),
  changeList: document.querySelector("#changeList"),
  changeCount: document.querySelector("#changeCount"),
  diffView: document.querySelector("#diffView"),
  commitMessage: document.querySelector("#commitMessage"),
  commitButton: document.querySelector("#commitButton"),
  settingsDialog: document.querySelector("#settingsDialog"),
  actorInput: document.querySelector("#actorInput"),
  tokenInput: document.querySelector("#tokenInput"),
  saveSettingsButton: document.querySelector("#saveSettingsButton"),
  toast: document.querySelector("#toast"),
};

function requestHeaders(json = false) {
  const headers = {
    "X-Actor": localStorage.getItem("svnToolActor") || "",
    "X-Tool-Token": sessionStorage.getItem("svnToolToken") || "",
  };
  if (json) headers["Content-Type"] = "application/json";
  return headers;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...requestHeaders(Boolean(options.body)),
      ...(options.headers || {}),
    },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail || `请求失败（${response.status}）`;
    const output = payload.output ? `\n${payload.output}` : "";
    throw new Error(`${detail}${output}`);
  }
  return payload;
}

function notify(message, isError = false) {
  elements.toast.textContent = message;
  elements.toast.classList.toggle("error", isError);
  elements.toast.classList.add("visible");
  window.clearTimeout(notify.timeout);
  notify.timeout = window.setTimeout(
    () => elements.toast.classList.remove("visible"),
    3500,
  );
}

function setBusy(button, busy, busyText) {
  if (!button.dataset.label) button.dataset.label = button.textContent.trim();
  button.disabled = busy;
  button.textContent = busy ? busyText : button.dataset.label;
}

function isEditorDirty() {
  return (
    state.currentFile &&
    elements.editor.value !== state.originalContent
  );
}

function updateSaveState() {
  elements.saveButton.disabled = !isEditorDirty();
}

async function loadHealth() {
  const health = await api("/api/health");
  if (!health.ok) {
    elements.connectionState.textContent = "未连接";
    elements.connectionState.className = "badge error";
    elements.repositoryInfo.textContent = `${health.error}（${health.workingCopy}）`;
    return false;
  }
  elements.connectionState.textContent = `r${health.svn.revision}`;
  elements.connectionState.className = "badge success";
  elements.repositoryInfo.textContent =
    `${health.svn.url} · ${health.svn.path}`;
  return true;
}

async function loadFiles(query = "") {
  const payload = await api(
    `/api/files?query=${encodeURIComponent(query)}`,
  );
  state.files = payload.files;
  elements.fileCount.textContent = `${state.files.length} 个`;
  elements.fileList.replaceChildren();
  elements.fileList.classList.toggle("empty-state", !state.files.length);
  if (!state.files.length) {
    elements.fileList.textContent = "没有匹配的配置文件";
    return;
  }

  for (const path of state.files) {
    const button = document.createElement("button");
    button.className = "file-item";
    button.textContent = path;
    button.title = path;
    button.classList.toggle("active", state.currentFile?.path === path);
    button.addEventListener("click", () => openFile(path));
    elements.fileList.append(button);
  }
}

async function openFile(path) {
  if (
    isEditorDirty() &&
    !window.confirm("当前文件尚未保存，确定放弃修改吗？")
  ) {
    return;
  }
  try {
    const file = await api(`/api/file?path=${encodeURIComponent(path)}`);
    state.currentFile = file;
    state.originalContent = file.content;
    elements.editorTitle.textContent = file.path;
    elements.editorMeta.textContent =
      `${file.encoding} · ${file.sha256.slice(0, 10)}`;
    elements.editor.value = file.content;
    elements.editor.disabled = false;
    updateSaveState();
    for (const button of elements.fileList.querySelectorAll(".file-item")) {
      button.classList.toggle("active", button.textContent === path);
    }
  } catch (error) {
    notify(error.message, true);
  }
}

async function saveCurrentFile() {
  if (!state.currentFile || !isEditorDirty()) return;
  setBusy(elements.saveButton, true, "保存中…");
  try {
    const saved = await api("/api/file", {
      method: "PUT",
      body: JSON.stringify({
        path: state.currentFile.path,
        content: elements.editor.value,
        sha256: state.currentFile.sha256,
        encoding: state.currentFile.encoding,
      }),
    });
    state.currentFile = saved;
    state.originalContent = saved.content;
    elements.editorMeta.textContent =
      `${saved.encoding} · ${saved.sha256.slice(0, 10)}`;
    notify("文件已保存到工作副本");
    await loadStatus();
  } catch (error) {
    notify(error.message, true);
  } finally {
    setBusy(elements.saveButton, false, "");
    updateSaveState();
  }
}

async function loadStatus() {
  try {
    const payload = await api("/api/status");
    state.changes = payload.files;
    const available = new Set(state.changes.map((item) => item.path));
    state.selectedChanges = new Set(
      [...state.selectedChanges].filter((path) => available.has(path)),
    );
    renderChanges();
    elements.connectionState.textContent = `r${payload.svn.revision}`;
  } catch (error) {
    notify(error.message, true);
  }
}

function renderChanges() {
  elements.changeCount.textContent = `${state.changes.length} 个`;
  elements.changeList.replaceChildren();
  elements.changeList.classList.toggle("empty-state", !state.changes.length);

  if (!state.changes.length) {
    elements.changeList.textContent = "工作副本没有变更";
    elements.diffView.textContent = "选择变更文件查看差异";
    elements.commitButton.disabled = true;
    return;
  }

  for (const change of state.changes) {
    const row = document.createElement("div");
    row.className = "change-item";

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = state.selectedChanges.has(change.path);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) state.selectedChanges.add(change.path);
      else state.selectedChanges.delete(change.path);
      updateCommitState();
    });

    const path = document.createElement("button");
    path.className = "path";
    path.textContent = change.path;
    path.title = "点击查看差异";
    path.addEventListener("click", () => showDiff(change.path));

    const badge = document.createElement("span");
    badge.className = "state";
    badge.textContent = change.item;

    row.append(checkbox, path, badge);
    elements.changeList.append(row);
  }
  updateCommitState();
}

function updateCommitState() {
  elements.commitButton.disabled =
    state.selectedChanges.size === 0 ||
    !elements.commitMessage.value.trim();
}

async function showDiff(path) {
  elements.diffView.textContent = "正在加载差异…";
  try {
    const payload = await api(`/api/diff?path=${encodeURIComponent(path)}`);
    elements.diffView.textContent = payload.diff || "该文件没有文本差异";
  } catch (error) {
    elements.diffView.textContent = error.message;
    notify(error.message, true);
  }
}

async function updateWorkingCopy() {
  if (isEditorDirty()) {
    notify("请先保存或放弃当前未保存内容", true);
    return;
  }
  if (
    state.changes.length &&
    !window.confirm("工作副本存在本地变更，更新可能产生冲突，是否继续？")
  ) {
    return;
  }

  setBusy(elements.updateButton, true, "更新中…");
  try {
    const result = await api("/api/update", { method: "POST" });
    notify(`更新完成，当前版本 r${result.revision}`);
    await Promise.all([loadFiles(elements.fileSearch.value), loadStatus()]);
    if (state.currentFile) await openFile(state.currentFile.path);
  } catch (error) {
    notify(error.message, true);
  } finally {
    setBusy(elements.updateButton, false, "");
  }
}

async function commitChanges() {
  const paths = [...state.selectedChanges];
  const message = elements.commitMessage.value.trim();
  if (!paths.length || !message) return;
  if (
    !window.confirm(
      `即将提交 ${paths.length} 个文件，提交可能触发自动发布。确定继续吗？`,
    )
  ) {
    return;
  }

  setBusy(elements.commitButton, true, "提交中…");
  try {
    const result = await api("/api/commit", {
      method: "POST",
      body: JSON.stringify({ paths, message }),
    });
    notify(`提交成功，当前版本 r${result.revision}`);
    state.selectedChanges.clear();
    elements.commitMessage.value = "";
    elements.diffView.textContent = result.output;
    await loadStatus();
    if (state.currentFile) await openFile(state.currentFile.path);
  } catch (error) {
    notify(error.message, true);
  } finally {
    setBusy(elements.commitButton, false, "");
    updateCommitState();
  }
}

function openSettings() {
  elements.actorInput.value = localStorage.getItem("svnToolActor") || "";
  elements.tokenInput.value = sessionStorage.getItem("svnToolToken") || "";
  elements.settingsDialog.showModal();
}

async function saveSettings(event) {
  event.preventDefault();
  localStorage.setItem("svnToolActor", elements.actorInput.value.trim());
  sessionStorage.setItem("svnToolToken", elements.tokenInput.value);
  elements.settingsDialog.close();
  try {
    if (await loadHealth()) {
      await Promise.all([loadFiles(), loadStatus()]);
      notify("身份设置已保存");
    }
  } catch (error) {
    notify(error.message, true);
  }
}

let searchTimer;
elements.fileSearch.addEventListener("input", () => {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(
    () => loadFiles(elements.fileSearch.value).catch((error) =>
      notify(error.message, true),
    ),
    250,
  );
});
elements.editor.addEventListener("input", updateSaveState);
elements.commitMessage.addEventListener("input", updateCommitState);
elements.saveButton.addEventListener("click", saveCurrentFile);
elements.updateButton.addEventListener("click", updateWorkingCopy);
elements.refreshStatusButton.addEventListener("click", loadStatus);
elements.commitButton.addEventListener("click", commitChanges);
elements.settingsButton.addEventListener("click", openSettings);
elements.saveSettingsButton.addEventListener("click", saveSettings);
window.addEventListener("beforeunload", (event) => {
  if (isEditorDirty()) event.preventDefault();
});

async function initialize() {
  try {
    if (await loadHealth()) {
      await Promise.all([loadFiles(), loadStatus()]);
    }
  } catch (error) {
    elements.connectionState.textContent = "连接失败";
    elements.connectionState.className = "badge error";
    elements.repositoryInfo.textContent = error.message;
    notify(error.message, true);
  }
}

initialize();
