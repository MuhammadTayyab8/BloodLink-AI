"use client";

import React, { use, useEffect, useState } from "react";
import Link from "next/link";
import { getTrackDetail } from "@/lib/api";
import type { RequestDetail } from "@/lib/types";
import { formatDateTime, formatTimeLeft } from "@/lib/utils";
import AgentDecisions from "@/components/request/AgentDecisions";
import WaveList from "@/components/request/WaveList";
import {
  Activity,
  ArrowLeft,
  Clock,
  FileImage,
  MapPin,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  User,
} from "lucide-react";

const STATUS_BADGE: Record<string, string> = {
  Screening: "bg-blue-500/10 text-blue-600",
  "Under Review": "bg-warning/15 text-warning",
  Active: "bg-warning/10 text-warning",
  Fulfilled: "bg-success/10 text-success",
  Canceled: "bg-muted text-muted-foreground",
  Expired: "bg-primary/10 text-primary",
};

interface PageProps {
  params: Promise<{ id: string }>;
}

export default function PublicTrackingDetailPage({ params }: PageProps) {
  const { id } = use(params);
  const requestId = Number.parseInt(id, 10);
  const [detail, setDetail] = useState<RequestDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!Number.isFinite(requestId) || requestId <= 0) {
      setError("Invalid Request ID.");
      setLoading(false);
      return;
    }

    let cancelled = false;

    const load = async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const data = await getTrackDetail(requestId);
        if (!cancelled) {
          setDetail(data);
          setError("");
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error && err.message.includes("404") ? "Request not found." : "Unable to load live tracking data.");
        }
      } finally {
        if (!cancelled && !silent) setLoading(false);
      }
    };

    load(false);
    const timer = setInterval(() => load(true), 8000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [requestId]);

  return (
    <div className="min-h-screen bg-background text-foreground flex flex-col font-sans antialiased">
      <nav className="sticky top-0 z-40 bg-card/85 backdrop-blur-md border-b border-border h-14 flex items-center justify-between px-4 sm:px-8">
        <Link href="/" className="flex items-center gap-2">
          <span className="text-xl" role="img" aria-label="blood drop">🩸</span>
          <span className="font-semibold text-foreground tracking-tight text-base">BloodLink AI</span>
        </Link>
        <div className="flex items-center gap-2 sm:gap-3">
          <Link
            href="/track"
            className="h-8 px-3 border border-border bg-card text-xs font-medium rounded hover:bg-muted/40 transition-colors flex items-center gap-1.5"
          >
            <Search className="w-3.5 h-3.5 text-muted-foreground" />
            <span className="hidden sm:inline">Track Another</span>
          </Link>
          <Link
            href="/"
            className="h-8 px-3 border border-border bg-card text-xs font-medium rounded hover:bg-muted/40 transition-colors flex items-center gap-1.5"
          >
            <ArrowLeft className="w-3.5 h-3.5 text-muted-foreground" />
            <span>Home</span>
          </Link>
        </div>
      </nav>

      <main className="flex-1 max-w-3xl w-full mx-auto p-4 sm:p-6">
        {loading ? (
          <div className="bg-card border border-border rounded-xl p-12 flex items-center justify-center font-mono text-xs text-muted-foreground">
            <RefreshCw className="w-4 h-4 animate-spin mr-2 text-primary" />
            Loading live dispatch tracker...
          </div>
        ) : error || !detail ? (
          <div className="bg-card border border-border rounded-xl p-8 text-center space-y-4">
            <Activity className="w-8 h-8 text-primary mx-auto" />
            <div className="space-y-1">
              <h1 className="text-base font-bold text-foreground">{error || "Request not found"}</h1>
              <p className="text-xs text-muted-foreground">
                Double-check the Request ID from your confirmation email or submit a new request on the home page.
              </p>
            </div>
            <div className="flex justify-center gap-3">
              <Link
                href="/track"
                className="h-9 px-4 border border-border bg-card hover:bg-muted/40 text-xs font-semibold rounded-md flex items-center"
              >
                Search Request ID
              </Link>
              <Link
                href="/"
                className="h-9 px-4 bg-primary hover:bg-primary/95 text-white text-xs font-semibold rounded-md flex items-center"
              >
                Back to Home
              </Link>
            </div>
          </div>
        ) : (
          <div className="bg-card border border-border rounded-xl shadow-sm overflow-hidden">
            {/* Header */}
            <div className="p-5 border-b border-border flex flex-wrap items-center justify-between gap-3 bg-muted/10">
              <div className="flex items-center gap-2.5 flex-wrap">
                <span className="font-mono text-sm font-bold text-foreground bg-muted px-2 py-0.5 rounded">
                  #{detail.request.id}
                </span>
                <span className="bg-primary/10 text-primary font-bold px-2.5 py-0.5 rounded text-xs">
                  {detail.request.blood_group}
                </span>
                <span className={`px-2.5 py-0.5 rounded-full text-xs font-semibold ${STATUS_BADGE[detail.request.status] ?? "bg-muted text-muted-foreground"}`}>
                  {detail.request.status}
                </span>
                <span className="text-xs font-medium text-muted-foreground">
                  Urgency: <strong className="text-foreground">{detail.request.urgency}</strong>
                </span>
              </div>
              <div className="flex items-center gap-1.5 text-[10px] font-mono text-muted-foreground">
                <span className="w-2 h-2 rounded-full bg-success animate-pulse" />
                <span>Live updates every 8s</span>
              </div>
            </div>

            <div className="p-5 space-y-6">
              {/* Summary grid */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                <div className="bg-background border border-border p-3 rounded-md">
                  <div className="flex items-center gap-1.5 text-muted-foreground mb-1">
                    <User className="w-3.5 h-3.5" />
                    <span className="text-[10px] font-medium uppercase tracking-wider">Patient ID</span>
                  </div>
                  <span className="font-semibold text-foreground font-mono">{detail.request.patient_id}</span>
                </div>
                <div className="bg-background border border-border p-3 rounded-md">
                  <div className="flex items-center gap-1.5 text-muted-foreground mb-1">
                    <MapPin className="w-3.5 h-3.5" />
                    <span className="text-[10px] font-medium uppercase tracking-wider">Hospital</span>
                  </div>
                  <span className="font-semibold text-foreground">{detail.request.hospital}</span>
                </div>
                <div className="bg-background border border-border p-3 rounded-md">
                  <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground mb-1">
                    Requested At
                  </div>
                  <span className="font-semibold text-foreground font-mono">{formatDateTime(detail.request.created_at)}</span>
                </div>
                <div className="bg-background border border-border p-3 rounded-md">
                  <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground mb-1">
                    Needed By
                  </div>
                  {detail.request.needed_by ? (
                    <div>
                      <span className="font-semibold text-foreground font-mono">{formatDateTime(detail.request.needed_by)}</span>
                      {detail.request.status === "Active" && (
                        <span className="block text-[10px] text-primary mt-0.5">{formatTimeLeft(detail.request.needed_by)}</span>
                      )}
                    </div>
                  ) : (
                    <span className="text-muted-foreground">Not specified</span>
                  )}
                </div>
              </div>

              {/* Progress bar */}
              <div className="border border-border p-4 rounded-md space-y-3 bg-background">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-muted-foreground font-medium">Secured blood units</span>
                  <span className="font-mono font-bold text-foreground">
                    {detail.request.units_confirmed} of {detail.request.units_required} units
                  </span>
                </div>
                <div className="w-full h-2.5 bg-border rounded-full overflow-hidden">
                  <div
                    className="h-full bg-success transition-all duration-300"
                    style={{ width: `${Math.min(100, detail.progress_percentage)}%` }}
                  />
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-muted-foreground font-mono">
                  <span>Progress: {detail.progress_percentage}%</span>
                  <span>
                    Accepted: {detail.live_donor_status.Accepted ?? 0} · Pending: {detail.live_donor_status.Pending ?? 0} · Maybe: {detail.live_donor_status.Maybe ?? 0}
                  </span>
                </div>
              </div>

              {/* Screening verdict */}
              {detail.request.screening_verdict && (
                <div
                  className={`p-3 rounded-md border text-xs flex gap-2 ${
                    detail.request.screening_verdict === "review"
                      ? "bg-warning/10 border-warning/30"
                      : "bg-success/5 border-success/20"
                  }`}
                >
                  {detail.request.screening_verdict === "review" ? (
                    <ShieldAlert className="w-4 h-4 text-warning shrink-0" />
                  ) : (
                    <ShieldCheck className="w-4 h-4 text-success shrink-0" />
                  )}
                  <div>
                    <p className="font-semibold text-foreground">
                      Screening: {detail.request.screening_verdict === "review" ? "pending operator review" : "cleared for donor outreach"}
                    </p>
                    <p className="text-muted-foreground">{detail.request.screening_reason}</p>
                  </div>
                </div>
              )}

              {detail.request.slip_summary && (
                <div className="p-3 rounded-md border border-border bg-background text-xs flex gap-2">
                  <FileImage className="w-4 h-4 text-blue-600 shrink-0" />
                  <div>
                    <p className="font-semibold text-foreground">Requisition slip (read by AI)</p>
                    <p className="text-muted-foreground">{detail.request.slip_summary}</p>
                  </div>
                </div>
              )}

              {(detail.request.notes || (detail.request.status === "Active" && detail.request.next_review_at)) && (
                <div className="text-[11px] text-muted-foreground space-y-1">
                  {detail.request.notes && (
                    <p>
                      <span className="font-semibold text-foreground">Notes:</span> {detail.request.notes}
                    </p>
                  )}
                  {detail.request.status === "Active" && detail.request.next_review_at && (
                    <p className="flex items-center gap-1">
                      <Clock className="w-3 h-3" /> Coordinator Agent reviews again {formatTimeLeft(detail.request.next_review_at)}
                    </p>
                  )}
                </div>
              )}

              <WaveList waves={detail.waves} />
              <AgentDecisions decisions={detail.ai_decisions ?? []} />

              {/* Audit timeline */}
              <div className="space-y-3 border-t border-border pt-4">
                <h3 className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">
                  Live Dispatch Timeline
                </h3>
                <div className="relative pl-4 space-y-4 before:absolute before:left-[5px] before:top-2 before:bottom-2 before:w-[1px] before:bg-border">
                  {detail.timeline.map((event) => (
                    <div key={event.id} className="relative text-xs">
                      <span className="absolute -left-[15px] top-1.5 w-2 h-2 rounded-full border border-card bg-primary" />
                      <div className="text-[10px] text-muted-foreground font-mono mb-0.5">
                        {formatDateTime(event.event_time)}
                      </div>
                      <p className="text-foreground leading-relaxed font-medium">{event.event_content}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
