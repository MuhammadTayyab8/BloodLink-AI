/**
 * Shows which LLM made an AI decision, e.g. "Gemini · 2.5-flash".
 * "rules" means every LLM was unavailable and the rule-based fallback decided.
 */
export default function ModelBadge({ model }: { model?: string | null }) {
  if (!model) return null;

  if (model === "rules") {
    return (
      <span className="px-1.5 py-0.5 rounded text-[9px] font-semibold bg-muted text-muted-foreground border border-border">
        Rule fallback
      </span>
    );
  }

  const [provider, ...rest] = model.split("/");
  const name = rest.join("/").replace(":free", "");
  const styles: Record<string, string> = {
    gemini: "bg-blue-500/10 text-blue-600 border-blue-500/20",
    groq: "bg-orange-500/10 text-orange-600 border-orange-500/20",
    openrouter: "bg-violet-500/10 text-violet-600 border-violet-500/20",
  };
  const label = provider.charAt(0).toUpperCase() + provider.slice(1);

  return (
    <span
      title={model}
      className={`px-1.5 py-0.5 rounded text-[9px] font-semibold border whitespace-nowrap ${
        styles[provider] ?? "bg-muted text-muted-foreground border-border"
      }`}
    >
      {label}
      {name && <span className="font-normal opacity-80"> · {name.replace(/^gemini-/, "")}</span>}
    </span>
  );
}
