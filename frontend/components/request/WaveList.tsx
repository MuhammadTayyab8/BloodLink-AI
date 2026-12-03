import type { DonorReplyStatus, OutreachWave } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const STATUS_STYLE: Record<DonorReplyStatus, string> = {
  Accepted: "bg-success/10 text-success",
  Declined: "bg-primary/10 text-primary",
  Maybe: "bg-blue-500/10 text-blue-600",
  Pending: "bg-warning/10 text-warning",
  "No Response": "bg-muted text-muted-foreground",
  "Not Needed": "bg-muted text-muted-foreground",
};

/** Every outreach wave: why it was sent, who was contacted, and each donor's reply. */
export default function WaveList({ waves }: { waves: OutreachWave[] }) {
  return (
    <section className="space-y-3 border-t border-border pt-4">
      <h3 className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">
        Outreach Waves ({waves.length})
      </h3>

      {waves.length === 0 ? (
        <div className="text-center py-4 bg-muted/15 border border-border border-dashed rounded text-xs text-muted-foreground">
          No donors contacted yet.
        </div>
      ) : (
        waves.map((wave) => (
          <div key={wave.wave_number} className="border border-border rounded-md bg-background overflow-hidden">
            <div className="bg-muted/30 px-3 py-2 border-b border-border">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-foreground">
                  Wave {wave.wave_number} · {wave.donors.length} donors
                </span>
                <span className="text-[10px] text-muted-foreground font-mono">{formatDateTime(wave.launched_at)}</span>
              </div>
              {wave.reason && <p className="text-[11px] text-muted-foreground mt-1 italic">“{wave.reason}”</p>}
            </div>

            <ul className="divide-y divide-border/60">
              {wave.donors.map((d) => (
                <li key={d.donor_id} className="p-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="font-medium text-foreground truncate">
                        {d.donor_name} <span className="text-muted-foreground font-normal">({d.blood_group})</span>
                      </p>
                      <p className="text-[10px] text-muted-foreground font-mono">
                        {d.phone ? `${d.phone} · ` : ""}{d.distance_km} km
                      </p>
                    </div>
                    <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold whitespace-nowrap ${STATUS_STYLE[d.status] ?? ""}`}>
                      {d.status}
                    </span>
                  </div>
                  {(d.available_at || d.note) && (
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      {d.available_at && <>Can come {formatDateTime(d.available_at)}. </>}
                      {d.note}
                    </p>
                  )}
                  {d.verification_status && (
                    <p className="mt-1 text-[10px] font-semibold text-success">Donation {d.verification_status.toLowerCase()}</p>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))
      )}
    </section>
  );
}
