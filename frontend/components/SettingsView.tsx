"use client";

import React, { useState, useEffect } from "react";
import type { SystemSettings } from "@/lib/types";
import { getSettings, updateSettings } from "@/lib/api";
import { RefreshCw, CheckCircle2, AlertCircle, Sliders, Mail, MessageSquare, Bot } from "lucide-react";

type NumberKey = "wave_multiplier" | "max_waves" | "response_timeout" | "follow_up_delay" | "emergency_threshold";

/** Every number setting, with what it really does in the backend. */
const NUMBER_FIELDS: { key: NumberKey; label: string; help: string; min: number; max: number }[] = [
  {
    key: "wave_multiplier",
    label: "Donors per unit",
    help: "Default wave size = units still needed × this number. The Coordinator Agent may choose a different size.",
    min: 1,
    max: 10,
  },
  {
    key: "max_waves",
    label: "Normal wave limit",
    help: "Waves before a request is escalated. The Coordinator Agent may send 2 extra waves in an emergency.",
    min: 1,
    max: 10,
  },
  {
    key: "response_timeout",
    label: "Donor reply window (minutes)",
    help: "How long a donor has to reply before counting as No Response. Halved for Critical requests.",
    min: 5,
    max: 720,
  },
  {
    key: "follow_up_delay",
    label: "Donation check after (minutes)",
    help: "After a donor accepts, wait this long, then ask donor and family whether the donation happened.",
    min: 10,
    max: 1440,
  },
  {
    key: "emergency_threshold",
    label: "Critical if deadline within (hours)",
    help: "A request whose deadline is this close is automatically marked Critical.",
    min: 0,
    max: 48,
  },
];

function parseChannels(value: string) {
  return new Set(value.split(",").map((c) => c.trim().toLowerCase()).filter(Boolean));
}

function StatusDot({ live, liveText, offText }: { live?: boolean; liveText: string; offText: string }) {
  return (
    <span className={`text-[10px] font-semibold ${live ? "text-success" : "text-warning"}`}>
      ● {live ? liveText : offText}
    </span>
  );
}

export default function SettingsView() {
  const [settings, setSettings] = useState<SystemSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [saveError, setSaveError] = useState("");

  useEffect(() => {
    getSettings()
      .then(setSettings)
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!settings) return;
    if (parseChannels(settings.preferred_channels).size === 0) {
      setSaveError("Pick at least one channel.");
      return;
    }
    setSaving(true);
    setSaveSuccess(false);
    setSaveError("");
    try {
      setSettings(await updateSettings(settings));
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSaving(false);
    }
  };

  const toggleChannel = (channel: "email" | "whatsapp") => {
    if (!settings) return;
    const channels = parseChannels(settings.preferred_channels);
    if (channels.has(channel)) channels.delete(channel);
    else channels.add(channel);
    setSettings({ ...settings, preferred_channels: [...channels].join(",") });
  };

  if (loading || !settings) {
    return (
      <div className="flex-1 flex items-center justify-center p-12 bg-background font-mono text-xs text-muted-foreground">
        {loading ? (
          <>
            <RefreshCw className="w-4 h-4 animate-spin mr-2" /> Loading settings...
          </>
        ) : (
          "Could not load settings. Is the backend running?"
        )}
      </div>
    );
  }

  const channels = parseChannels(settings.preferred_channels);
  const providers = settings.llm_providers ?? [];

  return (
    <div className="flex-1 overflow-y-auto bg-background">
      <form onSubmit={handleSave} className="max-w-3xl p-4 sm:p-6 space-y-8">
        {saveSuccess && (
          <div className="p-3 bg-success/10 border border-success/20 text-success text-xs rounded font-semibold flex items-center gap-1.5">
            <CheckCircle2 className="w-4 h-4" /> Settings saved.
          </div>
        )}
        {saveError && (
          <div className="p-3 bg-primary/10 border border-primary/20 text-primary text-xs rounded font-semibold flex items-center gap-1.5">
            <AlertCircle className="w-4 h-4" /> {saveError}
          </div>
        )}

        {/* Channels */}
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-foreground">Notification channels</h2>
          <p className="text-[11px] text-muted-foreground">
            How donors and families are contacted. Credentials live in the backend <code>.env</code>; without them messages
            are simulated and shown in Messages &amp; Inbox.
          </p>
          <div className="grid sm:grid-cols-2 gap-3">
            {([
              { id: "email", label: "Email", icon: Mail, live: settings.email_live, help: "SMTP: accept / decline links" },
              { id: "whatsapp", label: "WhatsApp", icon: MessageSquare, live: settings.whatsapp_live, help: "Meta Cloud API: donors reply in chat" },
            ] as const).map((c) => {
              const Icon = c.icon;
              const on = channels.has(c.id);
              return (
                <label
                  key={c.id}
                  className={`border rounded-lg p-3 flex items-start gap-3 cursor-pointer transition-colors ${
                    on ? "border-primary/50 bg-primary/[0.03]" : "border-border bg-card"
                  }`}
                >
                  <input type="checkbox" checked={on} onChange={() => toggleChannel(c.id)} className="mt-0.5 accent-primary" />
                  <div className="flex-1 space-y-0.5">
                    <div className="flex items-center justify-between">
                      <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                        <Icon className="w-3.5 h-3.5" /> {c.label}
                      </span>
                      <StatusDot live={c.live} liveText="Connected" offText="Simulated" />
                    </div>
                    <p className="text-[10px] text-muted-foreground">{c.help}</p>
                  </div>
                </label>
              );
            })}
          </div>
        </section>

        {/* Dispatch rules */}
        <section className="space-y-1">
          <h2 className="text-sm font-semibold text-foreground flex items-center gap-1.5">
            <Sliders className="w-4 h-4 text-primary" /> Dispatch rules
          </h2>
          <p className="text-[11px] text-muted-foreground pb-2">
            Defaults and limits for the agents. Safety rules (blood compatibility, 90-day gap between donations) are fixed in code.
          </p>
          {NUMBER_FIELDS.map((f) => (
            <div key={f.key} className="grid grid-cols-3 items-center gap-4 py-3 border-b border-border/60">
              <div className="col-span-2 space-y-0.5">
                <label htmlFor={f.key} className="text-xs font-semibold text-foreground block">
                  {f.label}
                </label>
                <span className="text-[10px] text-muted-foreground block">{f.help}</span>
              </div>
              <input
                id={f.key}
                type="number"
                min={f.min}
                max={f.max}
                required
                value={settings[f.key]}
                onChange={(e) => setSettings({ ...settings, [f.key]: parseInt(e.target.value) || f.min })}
                className="h-9 px-3 text-xs bg-background border border-border rounded-md text-foreground font-mono focus:outline-none focus:border-primary/50 text-right"
              />
            </div>
          ))}
        </section>

        {/* LLM chain (read-only, from .env) */}
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-foreground flex items-center gap-1.5">
            <Bot className="w-4 h-4 text-primary" /> AI model fallback chain
          </h2>
          <p className="text-[11px] text-muted-foreground">
            Tried top to bottom. A model that fails or hits its rate limit is skipped for a while. Set in <code>.env</code>{" "}
            (<code>GEMINI_API_KEY</code>, <code>GROQ_API_KEY</code>, <code>OPENROUTER_API_KEY</code> or <code>LLM_PROVIDERS</code>).
          </p>
          <ol className="border border-border rounded-lg bg-card divide-y divide-border/60 text-xs font-mono">
            {providers.map((p, i) => (
              <li key={p} className="px-3 py-2 flex gap-3">
                <span className="text-muted-foreground">{i + 1}.</span>
                <span className="text-foreground">{p}</span>
              </li>
            ))}
            <li className="px-3 py-2 flex gap-3 text-muted-foreground">
              <span>{providers.length + 1}.</span>
              <span>Rule-based fallback (always available)</span>
            </li>
          </ol>
          {providers.length === 0 && (
            <p className="text-[11px] text-warning">No LLM key configured: agents are running on rules only.</p>
          )}
        </section>

        <div className="flex justify-end border-t border-border pt-4">
          <button
            type="submit"
            disabled={saving}
            className="h-9 px-5 bg-primary hover:bg-primary/95 text-white text-xs font-semibold rounded-md flex items-center gap-1.5 disabled:opacity-50"
          >
            {saving && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
            Save settings
          </button>
        </div>
      </form>
    </div>
  );
}
