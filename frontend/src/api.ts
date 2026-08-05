let csrfToken = sessionStorage.getItem("csrfToken") || "";

export function setCsrfToken(value: string) {
  csrfToken = value;
  sessionStorage.setItem("csrfToken", value);
}

export function formatApiError(detail: unknown, status: number): string {
  const fallback = `请求失败（${status}）`;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (!item || typeof item !== "object") return String(item);
        const record = item as Record<string, unknown>;
        const location = Array.isArray(record.loc)
          ? record.loc.filter((part) => part !== "body").join(".")
          : "";
        const message =
          typeof record.msg === "string" ? record.msg : JSON.stringify(record);
        return location ? `${location}：${message}` : message;
      })
      .filter(Boolean);
    return messages.join("；") || fallback;
  }
  if (detail && typeof detail === "object") {
    const record = detail as Record<string, unknown>;
    for (const key of ["message", "detail", "error"]) {
      if (typeof record[key] === "string" && record[key]) {
        return record[key] as string;
      }
    }
    try {
      return JSON.stringify(detail);
    } catch {
      return fallback;
    }
  }
  return fallback;
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
      ...(options.headers || {}),
    },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = formatApiError(payload.detail, response.status);
    throw new Error(payload.output ? `${message}\n${payload.output}` : message);
  }
  return payload as T;
}
