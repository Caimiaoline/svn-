export function chatHistoryContent(content: string): string {
  if (content.length <= 4000) return content;
  return `${content.slice(0, 3000)}\n……（历史回答过长，已截断）……\n${content.slice(-900)}`;
}
