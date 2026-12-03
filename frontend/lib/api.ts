import type {
  DashboardData,
  BloodRequest,
  RequestDetail,
  Donor,
  SystemSettings,
  SystemNotification,
  AILog,
  BloodRequestCreate,
  ChatMessage,
  ChannelMessage,
} from "./types";

// Production (Vercel): same domain, Vercel routes /api/* to the backend. Dev: local FastAPI.
const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "production" ? "" : "http://localhost:8000");

let cachedToken: string | null = null;
let tokenPromise: Promise<string | null> | null = null;

export function clearAuthToken() {
  cachedToken = null;
}

async function getAuthToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  if (cachedToken) return cachedToken;
  if (!tokenPromise) {
    tokenPromise = fetch("/api/auth/session", { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) return null;
        const data = (await res.json()) as { token?: string };
        cachedToken = data.token ?? null;
        return cachedToken;
      })
      .catch(() => null)
      .finally(() => {
        tokenPromise = null;
      });
  }
  return tokenPromise;
}

function redirectToLoginIfNeeded() {
  if (typeof window !== "undefined" && window.location.pathname !== "/login") {
    const next = encodeURIComponent(window.location.pathname + window.location.search);
    window.location.href = `/login?next=${next}`;
  }
}

async function fetchApi<T>(
  endpoint: string,
  options?: RequestInit,
  config?: { publicEndpoint?: boolean }
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options?.headers as Record<string, string> | undefined),
  };

  if (!config?.publicEndpoint) {
    const token = await getAuthToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  const res = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  });

  if (res.status === 401 && !config?.publicEndpoint) {
    clearAuthToken();
    redirectToLoginIfNeeded();
    throw new Error("API Error 401: Authentication required");
  }

  if (!res.ok) {
    const errorBody = await res.text().catch(() => "Unknown error");
    throw new Error(`API Error ${res.status}: ${errorBody}`);
  }
  return res.json();
}

export async function logout(): Promise<void> {
  clearAuthToken();
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
}

// ---- Dashboard ----
export function getDashboard() {
  return fetchApi<DashboardData>("/api/dashboard");
}

// ---- Blood Requests ----
export function getRequests(params?: {
  hospital?: string;
  status?: string;
  blood_group?: string;
}) {
  const query = new URLSearchParams();
  if (params?.hospital) query.set("hospital", params.hospital);
  if (params?.status) query.set("status", params.status);
  if (params?.blood_group) query.set("blood_group", params.blood_group);
  const qs = query.toString();
  return fetchApi<BloodRequest[]>(`/api/requests${qs ? `?${qs}` : ""}`);
}

export function getRequestDetail(id: number) {
  return fetchApi<RequestDetail>(`/api/requests/${id}`);
}

export function getTrackDetail(id: number) {
  return fetchApi<RequestDetail>(`/api/track/${id}`, undefined, { publicEndpoint: true });
}

export function createRequest(data: BloodRequestCreate, email?: string) {
  const query = email ? `?email=${encodeURIComponent(email)}` : "";
  return fetchApi<BloodRequest>(
    `/api/requests${query}`,
    {
      method: "POST",
      body: JSON.stringify(data),
    },
    { publicEndpoint: true }
  );
}

export function launchNextWave(requestId: number) {
  return fetchApi<{ status: string; message: string }>(
    `/api/requests/${requestId}/wave`,
    { method: "POST" }
  );
}

export function fulfillRequest(requestId: number) {
  return fetchApi<{ status: string; message: string }>(
    `/api/requests/${requestId}/fulfill`,
    { method: "POST" }
  );
}

export function escalateRequest(requestId: number) {
  return fetchApi<{ status: string; message: string }>(
    `/api/requests/${requestId}/escalate`,
    { method: "POST" }
  );
}

// ---- Donors ----
export function getDonors(params?: {
  blood_group?: string;
  hospital_location?: string;
}) {
  const query = new URLSearchParams();
  if (params?.blood_group) query.set("blood_group", params.blood_group);
  if (params?.hospital_location)
    query.set("hospital_location", params.hospital_location);
  const qs = query.toString();
  return fetchApi<Donor[]>(`/api/donors${qs ? `?${qs}` : ""}`);
}

export function getDonorById(id: number) {
  return fetchApi<Donor>(`/api/donors/${id}`);
}

export function updateDonor(id: number, data: Partial<Donor>) {
  return fetchApi<Donor>(`/api/donors/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export function addDonor(data: Partial<Donor>) {
  return fetchApi<Donor>("/api/donors", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

// ---- Settings ----
export function getSettings() {
  return fetchApi<SystemSettings>("/api/settings");
}

export function updateSettings(data: Partial<SystemSettings>) {
  return fetchApi<SystemSettings>("/api/settings", {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

// ---- Notifications ----
export function getNotifications() {
  return fetchApi<SystemNotification[]>("/api/notifications");
}

export interface SentEmailItem {
  id: number;
  to: string;
  subject: string;
  body: string;
  sent_at: string;
}

export function getSentEmails() {
  return fetchApi<SentEmailItem[]>("/api/notifications/emails");
}

// ---- AI Logs ----
export function getAILogs() {
  return fetchApi<AILog[]>("/api/ai-logs");
}

// ---- Chat ----
export function sendChatMessage(data: ChatMessage) {
  return fetchApi<{ status: string; reply: string; sessionId: string; model?: string }>(
    "/api/chat",
    {
      method: "POST",
      body: JSON.stringify(data),
    },
    { publicEndpoint: true }
  );
}

// ---- Screening review ----
export function approveRequest(requestId: number) {
  return fetchApi<{ status: string; message: string }>(`/api/requests/${requestId}/approve`, { method: "POST" });
}

export function cancelRequest(requestId: number) {
  return fetchApi<{ status: string; message: string }>(`/api/requests/${requestId}/cancel`, { method: "POST" });
}

// ---- Conversations (WhatsApp + reply page) ----
export function getMessages() {
  return fetchApi<ChannelMessage[]>("/api/messages");
}

/** Pretend a phone number sent a WhatsApp message (only works while WhatsApp is not configured). */
export async function simulateWhatsApp(phone: string, text: string) {
  const token = await getAuthToken();
  const res = await fetch(`${API_BASE}/api/whatsapp/simulate`, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    body: new URLSearchParams({ phone, text }),
  });
  if (res.status === 401) {
    clearAuthToken();
    redirectToLoginIfNeeded();
    throw new Error("API Error 401: Authentication required");
  }
  if (!res.ok) throw new Error(`API Error ${res.status}: ${await res.text()}`);
  return (await res.json()) as { reply: string | null };
}
