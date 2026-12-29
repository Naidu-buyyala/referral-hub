import { useCallback, useEffect, useState } from "react";
import { Loader2, RefreshCw, Send } from "lucide-react";
import { Badge, Card, useToast } from "../components/ui";
import { useAuth } from "../context/AuthContext";

interface AdminTicket {
  id: string;
  email: string;
  category: string;
  referral_request_id: string | null;
  subject: string;
  message: string;
  status: "open" | "in_progress" | "resolved";
  admin_reply: string | null;
  created_at: string | null;
}

export default function AdminSupportPage() {
  const { authFetch } = useAuth();
  const { pushToast } = useToast();
  const [tickets, setTickets] = useState<AdminTicket[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("");
  const [replies, setReplies] = useState<Record<string, string>>({});
  const [savingId, setSavingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const qs = filter ? `?status_filter=${encodeURIComponent(filter)}` : "";
      const res = await authFetch(`/api/v1/admin/support/tickets${qs}`);
      if (!res.ok) throw new Error("Failed to load support tickets.");
      setTickets(await res.json());
    } catch (err) {
      pushToast({ type: "error", title: "Error", description: err instanceof Error ? err.message : "Failed" });
    } finally {
      setLoading(false);
    }
  }, [authFetch, filter, pushToast]);

  useEffect(() => {
    load();
  }, [load]);

  async function updateTicket(id: string, status: "open" | "in_progress" | "resolved") {
    setSavingId(id);
    try {
      const res = await authFetch(`/api/v1/admin/support/tickets/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status,
          admin_reply: replies[id] !== undefined ? replies[id] : undefined,
        }),
      });
      if (!res.ok) throw new Error("Update failed.");
      const updated = (await res.json()) as AdminTicket;
      setTickets((prev) => prev.map((t) => (t.id === id ? updated : t)));
      pushToast({ type: "success", title: "Updated", description: `Ticket marked ${status}.` });
    } catch (err) {
      pushToast({ type: "error", title: "Error", description: err instanceof Error ? err.message : "Failed" });
    } finally {
      setSavingId(null);
    }
  }

  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Support Tickets Queue</h1>
          <p className="text-xs text-slate-500">Admin-only inbox (`require_admin` enforced).</p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold"
          >
            <option value="">All Statuses</option>
            <option value="open">Open</option>
            <option value="in_progress">In Progress</option>
            <option value="resolved">Resolved</option>
          </select>
          <button
            type="button"
            onClick={load}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {loading ? (
        <div className="py-12 text-center text-sm text-slate-500">
          <Loader2 className="mx-auto h-5 w-5 animate-spin" />
        </div>
      ) : tickets.length === 0 ? (
        <Card className="p-8 text-center text-sm text-slate-500">No support tickets found.</Card>
      ) : (
        <div className="space-y-4">
          {tickets.map((t) => (
            <Card key={t.id} className="p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">{t.subject}</h3>
                  <p className="text-xs text-slate-500">
                    {t.email} · {t.category.replace("_", " ")} · {t.created_at ? new Date(t.created_at).toLocaleString() : ""}
                  </p>
                </div>
                <Badge variant={t.status === "resolved" ? "emerald" : t.status === "in_progress" ? "amber" : "indigo"}>
                  {t.status.replace("_", " ")}
                </Badge>
              </div>
              <p className="mt-2 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">{t.message}</p>
              <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                <input
                  type="text"
                  value={replies[t.id] ?? t.admin_reply ?? ""}
                  onChange={(e) => setReplies((prev) => ({ ...prev, [t.id]: e.target.value }))}
                  placeholder="Write admin reply..."
                  className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  disabled={savingId === t.id}
                  onClick={() => updateTicket(t.id, "in_progress")}
                  className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800 hover:bg-amber-100"
                >
                  In Progress
                </button>
                <button
                  type="button"
                  disabled={savingId === t.id}
                  onClick={() => updateTicket(t.id, "resolved")}
                  className="inline-flex items-center justify-center gap-1 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  <Send className="h-3.5 w-3.5" /> Resolve
                </button>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
