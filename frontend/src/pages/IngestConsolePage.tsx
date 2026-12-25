import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Download,
  Loader2,
  RefreshCw,
  Search,
  ShieldAlert,
  Square,
} from "lucide-react";
import { Badge, Card, useToast } from "../components/ui";
import { useAuth } from "../context/AuthContext";

type StatusFilter = "all" | "verified" | "partial" | "waf" | "manual" | "failed";

interface IngestCompanyRow {
  id: string;
  name: string;
  slug: string;
  ats_type: string | null;
  ats_slug: string | null;
  career_portal_url: string;
  active_jobs_count: number;
  last_sync_status: string | null;
  last_sync_message: string | null;
  last_synced_at: string | null;
  last_duration_ms: number;
}

interface IngestSummary {
  total_companies: number;
  verified_count: number;
  partial_count: number;
  waf_count: number;
  manual_count: number;
  failed_count?: number;
  total_active_jobs: number;
}

interface IngestCompaniesResponse {
  items: IngestCompanyRow[];
  total: number;
  limit: number;
  offset: number;
  summary: IngestSummary;
}

interface BulkSyncProgress {
  status: "idle" | "running" | "completed" | "cancelled" | "error";
  total: number;
  processed: number;
  succeeded: number;
  failed: number;
  jobs_upserted: number;
  rate_per_sec?: number;
  eta_seconds?: number;
  active_workers?: number;
  duration_ms: number;
  current_chunk: number;
  total_chunks: number;
  current_companies: string[];
  cancel_requested: boolean;
  last_error?: string;
  started_at?: string | null;
  finished_at?: string | null;
}

const PAGE_SIZE = 50;

const LIMIT_OPTIONS = [
  { value: 50, label: "50 / company (Fast)" },
  { value: 100, label: "100 / company" },
  { value: 250, label: "250 / company (Default)" },
  { value: 500, label: "500 / company (Max)" },
  { value: 0, label: "All active on portals" },
] as const;

function StatusBadge({ row }: { row: IngestCompanyRow }) {
  const ats = (row.ats_type || "").toLowerCase();
  const msg = (row.last_sync_message || "").toLowerCase();
  if (row.active_jobs_count > 0) {
    return (
      <Badge variant="emerald">
        <CheckCircle2 className="h-3 w-3" />
        Verified
      </Badge>
    );
  }
  if (ats === "manual") {
    return <Badge variant="slate">Manual</Badge>;
  }
  if (
    ats === "playwright_workday" ||
    ats === "scout_indexed" ||
    msg.includes("429") ||
    msg.includes("403") ||
    msg.includes("cloudflare") ||
    msg.includes("blocked by portal")
  ) {
    return (
      <Badge variant="amber">
        <ShieldAlert className="h-3 w-3" />
        WAF / Queued
      </Badge>
    );
  }
  if ((row.last_sync_status || "").toLowerCase() === "error") {
    return (
      <Badge variant="rose">
        <AlertCircle className="h-3 w-3" />
        Error
      </Badge>
    );
  }
  return (
    <Badge variant="slate">
      <Clock className="h-3 w-3" />
      Partial
    </Badge>
  );
}

function TableSkeleton() {
  return (
    <div className="divide-y divide-slate-100">
      {Array.from({ length: 10 }).map((_, idx) => (
        <div
          key={idx}
          className="flex items-center justify-between gap-4 px-5 py-3.5 animate-pulse"
        >
          <div className="space-y-2 w-1/3">
            <div className="h-4 w-40 rounded bg-slate-200" />
            <div className="h-3 w-24 rounded bg-slate-100" />
          </div>
          <div className="h-5 w-20 rounded-full bg-slate-200" />
          <div className="h-4 w-16 rounded bg-slate-200" />
          <div className="h-4 w-48 rounded bg-slate-100" />
          <div className="h-8 w-20 rounded-lg bg-slate-200" />
        </div>
      ))}
    </div>
  );
}

export default function IngestConsolePage() {
  const { authFetch } = useAuth();
  const { pushToast } = useToast();

  const [items, setItems] = useState<IngestCompanyRow[]>([]);
  const [total, setTotal] = useState(0);
  const [summary, setSummary] = useState<IngestSummary>({
    total_companies: 0,
    verified_count: 0,
    partial_count: 0,
    waf_count: 0,
    manual_count: 0,
    total_active_jobs: 0,
  });
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [colCompany, setColCompany] = useState("");
  const [colAts, setColAts] = useState("");
  const [colStatus, setColStatus] = useState<"all" | "success" | "partial" | "error">("all");
  const [colJobs, setColJobs] = useState<"all" | "gt0" | "eq0" | "gte50" | "gte100">("all");
  const [colDiag, setColDiag] = useState("");
  const [page, setPage] = useState(0);
  const [limitPerCompany, setLimitPerCompany] = useState<number>(250);
  const [syncingSlug, setSyncingSlug] = useState<string | null>(null);
  const [isSyncingAll, setIsSyncingAll] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [syncProgress, setSyncProgress] = useState<BulkSyncProgress | null>(null);
  const prevSyncStatusRef = useRef<string>("idle");
  const lastFetchedQueryRef = useRef<string | null>(null);

  // 300ms debounce for search input
  useEffect(() => {
    const id = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setPage(0);
    }, 300);
    return () => window.clearTimeout(id);
  }, [searchInput]);

  const fetchCompanies = useCallback(async (force = false) => {
    const qs = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(page * PAGE_SIZE),
      status: statusFilter,
    });
    if (debouncedSearch) {
      qs.set("search", debouncedSearch);
    }
    const queryKey = qs.toString();
    if (!force && lastFetchedQueryRef.current === queryKey) {
      return;
    }
    lastFetchedQueryRef.current = queryKey;
    setLoading(true);
    try {
      const res = await authFetch(`/api/v1/admin/ingest/companies?${queryKey}`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Failed to load companies (HTTP ${res.status})`);
      }
      const data: IngestCompaniesResponse = await res.json();
      setItems(data.items);
      setTotal(data.total);
      setSummary(data.summary);
      setErrorBanner(null);
    } catch (err) {
      lastFetchedQueryRef.current = null;
      setErrorBanner(
        err instanceof Error ? err.message : "Could not connect to FastAPI backend."
      );
    } finally {
      setLoading(false);
    }
  }, [authFetch, page, statusFilter, debouncedSearch]);

  useEffect(() => {
    fetchCompanies();
  }, [fetchCompanies]);

  const pollSyncStatus = useCallback(async () => {
    try {
      const res = await authFetch("/api/v1/admin/ingest/sync-status");
      if (!res.ok) return null;
      const st: BulkSyncProgress = await res.json();
      setSyncProgress(st);
      const prev = prevSyncStatusRef.current;
      prevSyncStatusRef.current = st.status;
      if (st.status === "running") {
        setIsSyncingAll(true);
        setSyncingSlug("__all__");
      } else {
        setIsSyncingAll((curr) => (syncingSlug === "__waf__" ? curr : false));
        setSyncingSlug((curr) => (curr === "__all__" ? null : curr));
        if (prev === "running" && (st.status === "completed" || st.status === "cancelled")) {
          fetchCompanies(true);
          pushToast({
            type: st.status === "completed" ? "success" : "info",
            title: st.status === "completed" ? "Bulk Sync Complete" : "Bulk Sync Cancelled",
            description: `${st.processed}/${st.total} companies • ${(st.jobs_upserted ?? 0).toLocaleString()} jobs upserted in ${((st.duration_ms ?? 0) / 1000).toFixed(1)}s.`,
          });
        }
      }
      return st;
    } catch {
      return null;
    }
  }, [authFetch, fetchCompanies, pushToast, syncingSlug]);

  // Check status once on mount
  useEffect(() => {
    pollSyncStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Poll every 2000ms strictly while status === "running"
  useEffect(() => {
    if (syncProgress?.status !== "running") return;
    const id = window.setInterval(() => {
      pollSyncStatus();
    }, 2000);
    return () => window.clearInterval(id);
  }, [syncProgress?.status, pollSyncStatus]);

  async function handleCancelSync() {
    try {
      const res = await authFetch("/api/v1/admin/ingest/sync-cancel", {
        method: "POST",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setSyncProgress((curr) =>
        curr ? { ...curr, cancel_requested: true } : curr
      );
      pushToast({
        type: "info",
        title: "Cancel Requested",
        description: "Stopping cleanly after the current chunk finishes.",
      });
    } catch {
      pushToast({
        type: "error",
        title: "Cancel Failed",
        description: "Could not send cancel request to backend.",
      });
    }
  }

  async function handleSyncSingle(slug: string, name: string) {
    setSyncingSlug(slug);
    setErrorBanner(null);
    try {
      const res = await authFetch(
        `/api/v1/admin/ingest/companies/${encodeURIComponent(slug)}/sync?limit_per_company=${limitPerCompany}`,
        { method: "POST" }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Sync failed (HTTP ${res.status})`);
      }
      pushToast({
        type: "success",
        title: `Sync Queued: ${name}`,
        description: "Running in background. Refreshing shortly...",
      });
      window.setTimeout(() => {
        fetchCompanies(true);
      }, 4500);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Sync failed.";
      setErrorBanner(msg);
      pushToast({ type: "error", title: "Sync Failed", description: msg });
    } finally {
      setSyncingSlug(null);
    }
  }

  async function handleSyncSection(section: StatusFilter, sectionLabel: string) {
    if (section === "manual") return;
    setIsSyncingAll(true);
    setSyncingSlug(`__section_${section}__`);
    setErrorBanner(null);
    try {
      const qs = new URLSearchParams({
        limit_per_company: String(limitPerCompany),
        status: section,
      });
      if (colAts && colAts.trim()) {
        qs.set("ats_type", colAts.trim());
      }
      const res = await authFetch(`/api/v1/admin/ingest/bulk-sync?${qs.toString()}`, {
        method: "POST",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Section sync failed (HTTP ${res.status})`);
      }
      const data = await res.json();
      pushToast({
        type: "success",
        title: data.already_running
          ? "Bulk Sync Already Running"
          : `Syncing ${sectionLabel} Section (202 Accepted)`,
        description: "Running in parallel chunks. Live progress updates every 2s.",
      });
      await pollSyncStatus();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Section sync could not start.";
      setErrorBanner(msg);
      pushToast({ type: "error", title: "Section Sync Failed", description: msg });
      setIsSyncingAll(false);
      setSyncingSlug(null);
    }
  }

  async function handleSyncFailed() {
    setIsSyncingAll(true);
    setSyncingSlug("__failed__");
    setErrorBanner(null);
    try {
      const res = await authFetch(
        `/api/v1/admin/ingest/bulk-sync?limit_per_company=${limitPerCompany}&only_failed=true`,
        { method: "POST" }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Retry failed sync error (HTTP ${res.status})`);
      }
      const data = await res.json();
      pushToast({
        type: "success",
        title: data.already_running ? "Bulk Sync Already Running" : "Retrying Failed Companies (202 Accepted)",
        description: "Syncing only companies currently in Error status. Live progress updates every 2s.",
      });
      await pollSyncStatus();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed retry could not start.";
      setErrorBanner(msg);
      pushToast({ type: "error", title: "Retry Failed", description: msg });
      setIsSyncingAll(false);
      setSyncingSlug(null);
    }
  }

  async function handleSyncAll() {
    setIsSyncingAll(true);
    setSyncingSlug("__all__");
    setErrorBanner(null);
    try {
      const res = await authFetch(
        `/api/v1/admin/ingest/bulk-sync?limit_per_company=${limitPerCompany}`,
        { method: "POST" }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Bulk sync failed (HTTP ${res.status})`);
      }
      const data = await res.json();
      pushToast({
        type: "success",
        title: data.already_running ? "Bulk Sync Already Running" : "Bulk Sync Started (202 Accepted)",
        description: "Running in parallel chunks of 50. Live progress updates every 2s.",
      });
      await pollSyncStatus();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Live fetch failed.";
      setErrorBanner(msg);
      pushToast({ type: "error", title: "Sync Failed", description: msg });
      setIsSyncingAll(false);
      setSyncingSlug(null);
    }
  }

  async function handleSyncWaf() {
    setIsSyncingAll(true);
    setSyncingSlug("__waf__");
    setErrorBanner(null);
    try {
      const res = await authFetch(`/api/v1/ingest/waf-sync?mode=all`, {
        method: "POST",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `WAF sync failed (HTTP ${res.status})`);
      }
      const data = await res.json();
      pushToast({
        type: "success",
        title: "WAF / Playwright Sync Complete",
        description: `Synced ${(data.jobs_synced ?? 0).toLocaleString()} India jobs across ${data.telemetry?.length ?? 0} WAF-protected companies.`,
      });
      fetchCompanies(true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "WAF sync failed.";
      setErrorBanner(msg);
      pushToast({ type: "error", title: "WAF Sync Failed", description: msg });
    } finally {
      setIsSyncingAll(false);
      setSyncingSlug(null);
    }
  }

  async function handleDownloadJson() {
    try {
      const res = await authFetch("/api/v1/ingest/preview");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const payload = await res.json();
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "phase1_verified_jobs.json";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch {
      pushToast({
        type: "error",
        title: "Export Failed",
        description: "Could not download JSON preview.",
      });
    }
  }

  const startRow = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const endRow = Math.min((page + 1) * PAGE_SIZE, total);
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const tabs: { key: StatusFilter; label: string; count: number; activeCls: string }[] = [
    { key: "all", label: "All", count: summary.total_companies, activeCls: "bg-slate-900 text-white" },
    { key: "verified", label: "Verified (>0 Jobs)", count: summary.verified_count, activeCls: "bg-emerald-600 text-white" },
    { key: "partial", label: "Partial / 0 Jobs", count: summary.partial_count, activeCls: "bg-slate-700 text-white" },
    { key: "failed", label: "Failed / Errors", count: summary.failed_count ?? 0, activeCls: "bg-rose-600 text-white" },
    { key: "waf", label: "WAF / Playwright", count: summary.waf_count, activeCls: "bg-amber-600 text-white" },
    { key: "manual", label: "Manual", count: summary.manual_count, activeCls: "bg-indigo-600 text-white" },
  ];

  return (
    <div className="space-y-5">
      {/* Header Toolbar */}
      <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
        <div>
          <h1 className="text-xl font-bold text-slate-900">
            Admin Job Ingestion &amp; PostgreSQL Sync
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Active India jobs in PostgreSQL:{" "}
            <span className="font-mono font-bold text-slate-900 tabular-nums">
              {summary.total_active_jobs.toLocaleString()}
            </span>{" "}
            across{" "}
            <span className="font-mono font-semibold text-slate-700 tabular-nums">
              {summary.total_companies.toLocaleString()}
            </span>{" "}
            companies
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            aria-label="Fetch limit per company"
            value={limitPerCompany}
            onChange={(e) => setLimitPerCompany(Number(e.target.value))}
            disabled={isSyncingAll}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 focus:border-indigo-500 focus:outline-none disabled:opacity-60"
          >
            {LIMIT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={handleSyncAll}
            disabled={isSyncingAll}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-70"
          >
            {syncingSlug === "__all__" ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Syncing All...
              </>
            ) : (
              <>
                <RefreshCw className="h-4 w-4" />
                Sync All {summary.total_companies.toLocaleString()}
              </>
            )}
          </button>

          <button
            type="button"
            onClick={handleSyncWaf}
            disabled={isSyncingAll}
            className="inline-flex items-center gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2 text-sm font-semibold text-amber-800 transition hover:bg-amber-100 disabled:opacity-60"
          >
            {syncingSlug === "__waf__" ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Syncing WAF...
              </>
            ) : (
              <>
                <RefreshCw className="h-4 w-4" />
                Sync WAF / Playwright
              </>
            )}
          </button>

          {(summary.failed_count ?? 0) > 0 && (
            <button
              type="button"
              onClick={handleSyncFailed}
              disabled={isSyncingAll}
              className="inline-flex items-center gap-2 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2 text-sm font-semibold text-rose-800 transition hover:bg-rose-100 disabled:opacity-60"
            >
              {syncingSlug === "__failed__" ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Syncing Failed...
                </>
              ) : (
                <>
                  <RefreshCw className="h-4 w-4" />
                  Sync All Failed ({(summary.failed_count ?? 0).toLocaleString()})
                </>
              )}
            </button>
          )}

          <button
            type="button"
            onClick={handleDownloadJson}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-4 w-4" />
            JSON
          </button>
        </div>
      </Card>

      {/* Live Bulk Sync Progress Banner */}
      {syncProgress && syncProgress.status !== "idle" && (
        <div
          className={`rounded-2xl border px-5 py-4 shadow-xs ${
            syncProgress.status === "running"
              ? "border-indigo-200 bg-indigo-50/70"
              : syncProgress.status === "completed"
                ? "border-emerald-200 bg-emerald-50/70"
                : syncProgress.status === "cancelled"
                  ? "border-amber-200 bg-amber-50/70"
                  : "border-rose-200 bg-rose-50/70"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              {syncProgress.status === "running" ? (
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
              ) : syncProgress.status === "completed" ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              ) : syncProgress.status === "cancelled" ? (
                <Square className="h-4 w-4 text-amber-600" />
              ) : (
                <AlertCircle className="h-4 w-4 text-rose-600" />
              )}
              <span className="text-sm font-semibold text-slate-900">
                {syncProgress.status === "running"
                  ? "Bulk Sync Running"
                  : syncProgress.status === "completed"
                    ? "Bulk Sync Completed"
                    : syncProgress.status === "cancelled"
                      ? "Bulk Sync Cancelled"
                      : "Bulk Sync Error"}
              </span>
              <span className="font-mono text-xs font-semibold text-slate-600 tabular-nums">
                {syncProgress.processed.toLocaleString()} /{" "}
                {syncProgress.total.toLocaleString()} (
                {syncProgress.total > 0
                  ? Math.round((syncProgress.processed / syncProgress.total) * 100)
                  : 0}
                %)
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="emerald">
                Succeeded: {syncProgress.succeeded.toLocaleString()}
              </Badge>
              <button
                type="button"
                onClick={() => {
                  setStatusFilter("failed");
                  setPage(0);
                }}
                title="View all failed companies"
                className="cursor-pointer transition hover:opacity-80"
              >
                <Badge variant="rose">
                  Failed: {syncProgress.failed.toLocaleString()} (View list)
                </Badge>
              </button>
              <Badge variant="indigo">
                Jobs upserted: {syncProgress.jobs_upserted.toLocaleString()}
              </Badge>
              <Badge variant="slate">
                Elapsed: {((syncProgress.duration_ms || 0) / 1000).toFixed(1)}s
              </Badge>
              <Badge variant="slate">
                Speed: {(syncProgress.rate_per_sec ?? 0).toFixed(1)} companies/sec • ETA:{" "}
                {(() => {
                  const eta = syncProgress.eta_seconds ?? 0;
                  if (eta <= 0 || syncProgress.status !== "running") return "—";
                  const m = Math.floor(eta / 60);
                  const s = eta % 60;
                  return m > 0 ? `~${m}m ${s}s` : `~${s}s`;
                })()}
              </Badge>
              {syncProgress.status !== "running" && syncProgress.finished_at && (
                <Badge variant="slate">
                  Last run: {new Date(syncProgress.finished_at).toLocaleString()}
                </Badge>
              )}
              {syncProgress.status === "running" && (
                <button
                  type="button"
                  onClick={handleCancelSync}
                  disabled={syncProgress.cancel_requested}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <Square className="h-3 w-3" />
                  {syncProgress.cancel_requested
                    ? "Stopping workers..."
                    : "Cancel Sync"}
                </button>
              )}
            </div>
          </div>

          <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-white/80">
            <div
              className={`h-full rounded-full transition-all duration-500 ${
                syncProgress.status === "running"
                  ? "bg-indigo-600 animate-pulse"
                  : syncProgress.status === "completed"
                    ? "bg-emerald-500"
                    : syncProgress.status === "cancelled"
                      ? "bg-amber-500"
                      : "bg-rose-500"
              }`}
              style={{
                width: `${
                  syncProgress.total > 0
                    ? Math.min(
                        100,
                        Math.round((syncProgress.processed / syncProgress.total) * 100)
                      )
                    : 0
                }%`,
              }}
            />
          </div>

          {syncProgress.status === "running" && (
            <p className="mt-2 text-xs text-slate-600">
              <span className="font-semibold text-slate-800">
                Active workers: {syncProgress.active_workers || 120}
              </span>
              {syncProgress.current_companies &&
                syncProgress.current_companies.length > 0 && (
                  <>
                    {" "}
                    • Fetching:{" "}
                    <span className="font-medium text-slate-800">
                      {syncProgress.current_companies.join(", ")}
                    </span>
                  </>
                )}
            </p>
          )}
        </div>
      )}

      {errorBanner && (
        <div className="flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorBanner}</span>
        </div>
      )}

      {/* Quick Filter Tabs + Debounced Search */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {tabs.map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => {
                setStatusFilter(tab.key);
                setPage(0);
              }}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                statusFilter === tab.key
                  ? tab.activeCls
                  : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              {tab.label} ({tab.count.toLocaleString()})
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search company or ATS slug..."
            className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      {/* Slim Paginated Companies Table */}
      <Card className="overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/70 px-5 py-2.5 text-xs font-medium text-slate-500">
          <span>
            Showing{" "}
            <strong className="font-semibold text-slate-800 tabular-nums">
              {startRow.toLocaleString()}–{endRow.toLocaleString()}
            </strong>{" "}
            of{" "}
            <strong className="font-semibold text-slate-800 tabular-nums">
              {total.toLocaleString()}
            </strong>
          </span>
          <div className="flex items-center gap-2">
            {statusFilter !== "all" && statusFilter !== "manual" && total > 0 && (
              <button
                type="button"
                onClick={() => {
                  const activeTab = tabs.find((t) => t.key === statusFilter);
                  handleSyncSection(statusFilter, activeTab?.label ?? statusFilter);
                }}
                disabled={isSyncingAll}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white shadow-2xs transition hover:bg-indigo-700 disabled:opacity-60"
              >
                {syncingSlug === `__section_${statusFilter}__` ? (
                  <>
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Syncing section...
                  </>
                ) : (
                  <>
                    <RefreshCw className="h-3 w-3" />
                    Sync All {tabs.find((t) => t.key === statusFilter)?.label ?? statusFilter} (
                    {total.toLocaleString()})
                  </>
                )}
              </button>
            )}
            <button
              type="button"
              onClick={() => fetchCompanies(true)}
              disabled={loading}
              className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-slate-600 hover:bg-slate-200/60"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>

        {loading ? (
          <TableSkeleton />
        ) : items.length === 0 ? (
          <div className="px-6 py-12 text-center text-sm text-slate-500">
            No companies match the current filter.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-100 text-sm">
              <thead className="bg-slate-50/50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-5 py-3">Company</th>
                  <th className="px-4 py-3">ATS</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Active Jobs</th>
                  <th className="px-4 py-3">Diagnostics</th>
                  <th className="px-5 py-3 text-right">Action</th>
                </tr>
                <tr className="bg-slate-100/70 font-normal normal-case tracking-normal">
                  <th className="px-5 py-2">
                    <input
                      type="text"
                      value={colCompany}
                      onChange={(e) => setColCompany(e.target.value)}
                      placeholder="Filter company..."
                      className="w-full min-w-[120px] rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none"
                    />
                  </th>
                  <th className="px-4 py-2">
                    <input
                      type="text"
                      value={colAts}
                      onChange={(e) => setColAts(e.target.value)}
                      placeholder="Filter ATS / slug..."
                      className="w-full min-w-[100px] rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none"
                    />
                  </th>
                  <th className="px-4 py-2">
                    <select
                      value={colStatus}
                      onChange={(e) =>
                        setColStatus(e.target.value as "all" | "success" | "partial" | "error")
                      }
                      className="w-full min-w-[90px] rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
                    >
                      <option value="all">All</option>
                      <option value="success">Success</option>
                      <option value="partial">Partial</option>
                      <option value="error">Error</option>
                    </select>
                  </th>
                  <th className="px-4 py-2 text-right">
                    <select
                      value={colJobs}
                      onChange={(e) =>
                        setColJobs(e.target.value as "all" | "gt0" | "eq0" | "gte50" | "gte100")
                      }
                      className="w-full min-w-[80px] rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
                    >
                      <option value="all">All</option>
                      <option value="gt0">&gt; 0</option>
                      <option value="eq0">0</option>
                      <option value="gte50">&ge; 50</option>
                      <option value="gte100">&ge; 100</option>
                    </select>
                  </th>
                  <th className="px-4 py-2">
                    <input
                      type="text"
                      value={colDiag}
                      onChange={(e) => setColDiag(e.target.value)}
                      placeholder="Filter error / msg..."
                      className="w-full min-w-[130px] rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none"
                    />
                  </th>
                  <th className="px-5 py-2 text-right">
                    {(colCompany || colAts || colStatus !== "all" || colJobs !== "all" || colDiag) && (
                      <button
                        type="button"
                        onClick={() => {
                          setColCompany("");
                          setColAts("");
                          setColStatus("all");
                          setColJobs("all");
                          setColDiag("");
                        }}
                        className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-50"
                      >
                        Clear
                      </button>
                    )}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {items
                  .filter((row) => {
                    if (colCompany.trim()) {
                      const q = colCompany.trim().toLowerCase();
                      if (
                        !(row.name || "").toLowerCase().includes(q) &&
                        !(row.slug || "").toLowerCase().includes(q)
                      ) {
                        return false;
                      }
                    }
                    if (colAts.trim()) {
                      const q = colAts.trim().toLowerCase();
                      if (
                        !(row.ats_type || "").toLowerCase().includes(q) &&
                        !(row.ats_slug || "").toLowerCase().includes(q)
                      ) {
                        return false;
                      }
                    }
                    if (colStatus !== "all") {
                      if ((row.last_sync_status || "").toLowerCase() !== colStatus) {
                        return false;
                      }
                    }
                    if (colJobs === "gt0" && row.active_jobs_count <= 0) return false;
                    if (colJobs === "eq0" && row.active_jobs_count !== 0) return false;
                    if (colJobs === "gte50" && row.active_jobs_count < 50) return false;
                    if (colJobs === "gte100" && row.active_jobs_count < 100) return false;
                    if (colDiag.trim()) {
                      const q = colDiag.trim().toLowerCase();
                      if (!(row.last_sync_message || "").toLowerCase().includes(q)) {
                        return false;
                      }
                    }
                    return true;
                  })
                  .map((row) => (
                  <tr key={row.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3">
                      <div className="font-semibold text-slate-900">{row.name}</div>
                      <a
                        href={row.career_portal_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-0.5 text-xs text-indigo-600 hover:underline"
                      >
                        Portal
                        <ArrowUpRight className="h-3 w-3" />
                      </a>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600">
                      <div>{row.ats_type || "—"}</div>
                      {row.ats_slug && (
                        <div className="max-w-[160px] truncate text-[11px] text-slate-400">
                          {row.ats_slug}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge row={row} />
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-bold tabular-nums text-slate-900">
                      {row.active_jobs_count.toLocaleString()}
                    </td>
                    <td className="max-w-xs px-4 py-3 text-xs text-slate-500">
                      <div className="truncate" title={row.last_sync_message || ""}>
                        {row.last_sync_message || "—"}
                      </div>
                      <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                        {row.last_duration_ms > 0 ? `${row.last_duration_ms} ms` : ""}
                        {row.last_synced_at
                          ? `${row.last_duration_ms > 0 ? " • " : ""}${new Date(row.last_synced_at).toLocaleString()}`
                          : ""}
                      </div>
                    </td>
                    <td className="px-5 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => handleSyncSingle(row.slug, row.name)}
                        disabled={syncingSlug === row.slug}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                      >
                        {syncingSlug === row.slug ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <RefreshCw className="h-3 w-3" />
                        )}
                        Sync
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination Controls */}
        <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/70 px-5 py-3">
          <span className="text-xs text-slate-500">
            Page{" "}
            <strong className="font-semibold text-slate-800 tabular-nums">
              {page + 1}
            </strong>{" "}
            of{" "}
            <strong className="font-semibold text-slate-800 tabular-nums">
              {totalPages}
            </strong>
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              disabled={page === 0 || loading}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              Previous
            </button>
            <button
              type="button"
              onClick={() => setPage((p) => (p + 1 < totalPages ? p + 1 : p))}
              disabled={page + 1 >= totalPages || loading}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </Card>
    </div>
  );
}
