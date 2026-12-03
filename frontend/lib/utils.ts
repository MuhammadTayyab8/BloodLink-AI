import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/**
 * The API stores UTC. Older responses omit the timezone suffix, and
 * `new Date("2026-11-25T10:00:00")` would treat that as *local* time,
 * shifting everything by 5 h in Pakistan. Treat suffix-less strings as UTC.
 */
export function parseServerDate(date: string | Date): Date {
  if (date instanceof Date) return date;
  const hasTz = /([zZ]|[+-]\d{2}:?\d{2})$/.test(date);
  return new Date(hasTz ? date : `${date}Z`);
}

/** "in 3h 20m" / "overdue 45m" relative to now. */
export function formatTimeLeft(date: string | Date): string {
  const diffMins = Math.round((parseServerDate(date).getTime() - Date.now()) / 60000);
  const abs = Math.abs(diffMins);
  const d = Math.floor(abs / 1440);
  const h = Math.floor((abs % 1440) / 60);
  const m = abs % 60;
  const text = [d ? `${d}d` : "", h ? `${h}h` : "", !d && (m || !h) ? `${m}m` : ""].filter(Boolean).join(" ");
  return diffMins >= 0 ? `in ${text}` : `overdue ${text}`;
}

/** Value for <input type="datetime-local" min=...> in the browser's local time. */
export function toDateTimeLocalValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function formatDate(date: string | Date): string {
  return parseServerDate(date).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function formatDateTime(date: string | Date): string {
  return parseServerDate(date).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

export function formatRelativeTime(date: string | Date): string {
  const now = new Date();
  const then = parseServerDate(date);
  const diffMs = now.getTime() - then.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  const diffHours = Math.floor(diffMins / 60);
  const diffDays = Math.floor(diffHours / 24);

  if (diffMins < 1) return "Just now";
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  return formatDate(date);
}
