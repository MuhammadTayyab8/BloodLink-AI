import { Bot, ShieldCheck, Compass, MessageCircle, UserCog } from "lucide-react";
import type { AILog } from "@/lib/types";
import { formatRelativeTime } from "@/lib/utils";
import ModelBadge from "./ModelBadge";

/** Icon per agent so operators can scan who decided what. */
function AgentIcon({ name }: { name: string }) {
  const cls = "w-3.5 h-3.5";
  if (name.startsWith("Screening")) return <ShieldCheck className={`${cls} text-blue-600`} />;
  if (name.startsWith("Coordinator")) return <Compass className={`${cls} text-primary`} />;
  if (name.startsWith("Donor Reply")) return <MessageCircle className={`${cls} text-success`} />;
  if (name.startsWith("Operator")) return <UserCog className={`${cls} text-muted-foreground`} />;
  return <Bot className={`${cls} text-muted-foreground`} />;
}

/** The AI's reasoning for this request, newest first. */
export default function AgentDecisions({ decisions }: { decisions: AILog[] }) {
  return (
    <section className="space-y-3 border-t border-border pt-4">
      <h3 className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">
        Agent Decisions ({decisions.length})
      </h3>
      {decisions.length === 0 ? (
        <p className="text-xs text-muted-foreground">No agent decisions yet.</p>
      ) : (
        <ul className="space-y-2">
          {decisions.slice(0, 12).map((d) => (
            <li key={d.id} className="border border-border rounded-md bg-background p-2.5 text-xs">
              <div className="flex items-center justify-between gap-2 mb-1">
                <span className="flex items-center gap-1.5 font-semibold text-foreground">
                  <AgentIcon name={d.agent_name} />
                  {d.agent_name}
                </span>
                <span className="flex items-center gap-1.5">
                  <ModelBadge model={d.model} />
                  <span className="text-[10px] text-muted-foreground font-mono">{formatRelativeTime(d.timestamp)}</span>
                </span>
              </div>
              <p className="text-muted-foreground leading-relaxed break-words">{d.action_taken}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
