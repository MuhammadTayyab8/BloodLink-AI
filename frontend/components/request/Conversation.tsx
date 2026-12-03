import type { ChannelMessage } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const CHANNEL_LABEL: Record<string, string> = { whatsapp: "WhatsApp", web: "Reply page", email: "Email" };

/** Chat-style view of WhatsApp / reply-page messages. "in" = from the person, "out" = from BloodLink AI. */
export default function Conversation({ messages, title = "Conversations" }: { messages: ChannelMessage[]; title?: string }) {
  return (
    <section className="space-y-3 border-t border-border pt-4">
      <h3 className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">
        {title} ({messages.length})
      </h3>
      {messages.length === 0 ? (
        <p className="text-xs text-muted-foreground">No messages yet.</p>
      ) : (
        <ul className="space-y-2">
          {messages.map((m) => {
            const incoming = m.direction === "in";
            return (
              <li key={m.id} className={`flex ${incoming ? "justify-start" : "justify-end"}`}>
                <div
                  className={`max-w-[85%] rounded-lg px-3 py-2 text-xs border ${
                    incoming ? "bg-background border-border" : "bg-success/10 border-success/20"
                  }`}
                >
                  <p className="whitespace-pre-wrap break-words text-foreground">{m.text}</p>
                  <p className="mt-1 text-[9px] text-muted-foreground font-mono flex gap-1.5 flex-wrap">
                    <span>{CHANNEL_LABEL[m.channel] ?? m.channel}</span>
                    <span>· {m.contact}</span>
                    <span>· {formatDateTime(m.created_at)}</span>
                    {m.status === "simulated" && <span className="text-warning">· simulated</span>}
                    {m.status === "failed" && <span className="text-primary" title={m.error ?? ""}>· failed</span>}
                  </p>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
