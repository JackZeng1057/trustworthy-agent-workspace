// Formatting helpers shared by the views. Text is always rendered as text by Vue.

export function tokens(n?: number | null): string {
  if (!n) return "0";
  return n >= 1_000_000 ? `${(n / 1_000_000).toFixed(2)}M` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

export function percent(part?: number | null, whole?: number | null): string {
  return whole ? `${(((part || 0) * 100) / whole).toFixed(1)}%` : "0%";
}

export function clock(seconds?: number | null): string {
  if (!seconds) return "";
  return new Date(seconds * 1000).toLocaleTimeString("zh-CN", { hour12: false });
}

export function bytes(n: number): string {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : n >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;
}

export function folderName(path?: string | null): string {
  if (!path) return "不使用工作区";
  return path.split(/[\\/]/).filter(Boolean).pop() || path;
}

export const STATUS: Record<string, string> = {
  completed: "已完成",
  running: "进行中",
  failed: "失败",
  budget_exceeded: "超出预算",
  interrupted: "已中断",
  awaiting_approval: "等待批准",
  empty: "未开始",
};

/** sessionStorage / localStorage that never throws (private mode, blocked storage). */
export function stored(kind: "session" | "local", key: string, value?: string): string | null {
  try {
    const area = kind === "session" ? sessionStorage : localStorage;
    if (value === undefined) return area.getItem(key);
    area.setItem(key, value);
  } catch {
    /* the page works without it */
  }
  return null;
}

export const sleep = (ms: number) => new Promise<void>((done) => setTimeout(done, ms));
