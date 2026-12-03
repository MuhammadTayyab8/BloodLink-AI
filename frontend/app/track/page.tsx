"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Search, Activity, ArrowRight, ShieldCheck } from "lucide-react";

export default function TrackLookupPage() {
  const router = useRouter();
  const [requestId, setRequestId] = useState("");
  const [error, setError] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = requestId.trim().replace(/^#/, "");
    if (!/^\d+$/.test(cleaned)) {
      setError("Please enter a valid numeric Request ID (for example: 4).");
      return;
    }
    setError("");
    router.push(`/track/${cleaned}`);
  };

  return (
    <div className="min-h-screen bg-background text-foreground flex flex-col font-sans antialiased">
      <nav className="sticky top-0 z-40 bg-card/85 backdrop-blur-md border-b border-border h-14 flex items-center justify-between px-4 sm:px-8">
        <Link href="/" className="flex items-center gap-2">
          <span className="text-xl" role="img" aria-label="blood drop">🩸</span>
          <span className="font-semibold text-foreground tracking-tight text-base">BloodLink AI</span>
        </Link>
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="h-8 px-3 border border-border bg-card text-xs font-medium rounded hover:bg-muted/40 transition-colors flex items-center"
          >
            Home
          </Link>
          <Link
            href="/dashboard"
            className="h-8 px-3 border border-border bg-card text-xs font-medium rounded hover:bg-muted/40 transition-colors flex items-center gap-1.5"
          >
            <Activity className="w-3.5 h-3.5 text-muted-foreground" />
            <span>Operator Panel</span>
          </Link>
        </div>
      </nav>

      <main className="flex-1 flex items-center justify-center p-4">
        <div className="w-full max-w-md bg-card border border-border rounded-xl shadow-lg p-6 space-y-5">
          <div className="space-y-1.5 text-center">
            <div className="w-10 h-10 rounded-full bg-primary/10 text-primary flex items-center justify-center mx-auto">
              <Search className="w-5 h-5" />
            </div>
            <h1 className="text-lg font-bold tracking-tight text-foreground">Live Blood Request Tracker</h1>
            <p className="text-xs text-muted-foreground">
              Enter your Request ID from your confirmation email or chat to see real-time donor outreach and fulfillment progress.
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-3">
            <div className="space-y-1">
              <label htmlFor="track-id" className="block text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">
                Request ID
              </label>
              <input
                id="track-id"
                type="text"
                inputMode="numeric"
                required
                placeholder="e.g. 4 or #4"
                value={requestId}
                onChange={(e) => setRequestId(e.target.value)}
                className="w-full h-10 px-3 text-xs bg-background border border-border rounded-md text-foreground font-mono placeholder:text-muted-foreground/60 focus:outline-none focus:border-primary/50 focus:ring-1 focus:ring-primary/20"
              />
            </div>

            {error && <p className="text-xs text-primary font-medium">{error}</p>}

            <button
              type="submit"
              className="w-full h-10 bg-primary hover:bg-primary/95 text-white text-xs font-semibold rounded-md flex items-center justify-center gap-2 transition-colors shadow-sm"
            >
              <span>View Live Progress</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </form>

          <div className="border-t border-border pt-4 flex items-center gap-2 text-[11px] text-muted-foreground">
            <ShieldCheck className="w-4 h-4 text-success shrink-0" />
            <span>Public tracking shows live progress without exposing private contact details.</span>
          </div>
        </div>
      </main>
    </div>
  );
}
