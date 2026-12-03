// ---- Domain Types ----

export interface Donor {
  id: number;
  name: string;
  email: string;
  phone: string;
  blood_group: string;
  location: string;
  latitude: number;
  longitude: number;
  is_available: boolean;
  donation_count: number;
  last_donation_date: string | null;
  distance_km?: number;
}

export interface BloodRequest {
  id: number;
  patient_id: string;
  hospital: string;
  blood_group: string;
  units_required: number;
  units_confirmed: number;
  urgency: "Critical" | "High" | "Medium" | "Low";
  status: RequestStatus;
  created_at: string;
  needed_by?: string | null;
  fulfilled_at?: string | null;
  escalated_at?: string | null;
  next_review_at?: string | null;
  notes?: string | null;
  source?: string | null;
  slip_summary?: string | null;
  requester_email?: string | null;
  requester_phone?: string | null;
  screening_verdict?: "clear" | "review" | null;
  screening_reason?: string | null;
}

export type RequestStatus = "Screening" | "Under Review" | "Active" | "Fulfilled" | "Canceled" | "Expired";

export interface TimelineEvent {
  id: number;
  event_time: string;
  event_content: string;
}

export type DonorReplyStatus = "Pending" | "Accepted" | "Declined" | "Maybe" | "No Response" | "Not Needed";

export interface WaveDonor {
  donor_id: number;
  donor_name: string;
  blood_group: string;
  status: DonorReplyStatus;
  phone: string;
  distance_km: number;
  responded_at: string | null;
  available_at: string | null;
  note: string | null;
  verification_status: string | null;
}

export interface OutreachWave {
  wave_number: number;
  launched_at: string;
  reason: string | null;
  donors: WaveDonor[];
}

/** One WhatsApp / web message to or from a donor or requester */
export interface ChannelMessage {
  id: number;
  channel: "whatsapp" | "email" | "web";
  direction: "in" | "out";
  contact: string;
  donor_id: number | null;
  request_id: number | null;
  text: string;
  status: "sent" | "simulated" | "failed" | "received";
  error: string | null;
  created_at: string;
}

export interface RequestDetail {
  request: BloodRequest;
  timeline: TimelineEvent[];
  progress_percentage: number;
  live_donor_status: Record<string, number>;
  waves: OutreachWave[];
  ai_decisions: AILog[];
  messages: ChannelMessage[];
}

// ---- Dashboard Types ----

export interface KPIs {
  active_requests: number;
  confirmed_donors: number;
  success_rate: string;
  average_match_time: string;
  units_secured_today: number;
  total_donors_contacted: number;
  response_rate: string;
  pending_responses: number;
  average_fulfillment_time: string;
  under_review?: number;
}

export interface EmergencyRequest {
  id: number;
  urgency: string;
  blood_group: string;
  hospital: string;
  units_required: number;
  units_confirmed: number;
  needed_by?: string | null;
}

export interface Analytics {
  request_trends: { date: string; requests: number }[];
  blood_group_demand: { blood_group: string; units: number }[];
  donor_response_rate: Record<string, number>;
  fulfillment_rate: Record<string, number>;
  hospital_distribution: { hospital: string; count: number }[];
  ai_agent_performance: { agent_name: string; count: number }[];
}

export interface DashboardData {
  kpis: KPIs;
  active_emergency_requests: EmergencyRequest[];
  analytics: Analytics;
}

// ---- Settings ----

export interface SystemSettings {
  id: number;
  wave_multiplier: number;
  max_waves: number;
  follow_up_delay: number;
  response_timeout: number;
  emergency_threshold: number;
  preferred_channels: string;
  whatsapp_live?: boolean;
  email_live?: boolean;
  llm_providers?: string[];
}

// ---- Notifications ----

export interface SystemNotification {
  id: number;
  message: string;
  notification_type: string;
  timestamp: string;
  is_read: boolean;
}

// ---- AI Logs ----

export interface AILog {
  id: number;
  agent_name: string;
  action_taken: string;
  request_id?: number | null;
  /** Which LLM answered (e.g. "gemini/gemini-4-hydrogen"), or "rules" when the fallback ran */
  model?: string | null;
  timestamp: string;
}

// ---- Request creation ----

export interface BloodRequestCreate {
  patient_id: string;
  hospital: string;
  blood_group: string;
  units_required: number;
  urgency: string;
  /** ISO-8601 (UTC) deadline; urgency auto-raises to Critical if it is close */
  needed_by?: string;
  notes?: string;
  requester_phone?: string;
}

export interface ChatMessage {
  message: string;
  email?: string;
  sessionId: string | undefined;
  /** Photo of the doctor's requisition slip as a data URL */
  image?: string;
}
