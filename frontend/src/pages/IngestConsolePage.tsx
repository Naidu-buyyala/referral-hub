import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Database,
  Download,
  Loader2,
  MapPin,
  RefreshCw,
  Search,
} from "lucide-react";
import {
  Badge,
  Card,
  CompanyLogo,
  useToast,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { apiUrl } from "../services/apiBase";
import type {
  CompanyTelemetry,
  IngestResultPayload,
  SupportedCompanyOut,
} from "../types/job";

type TelemetryFilter = "all" | "success" | "empty" | "attention";

function isAttentionTelemetry(t?: CompanyTelemetry): boolean {
  if (!t) return true;
  if (t.status === "error") return true;
  if (t.status !== "partial") return false;
  const msg = (t.error_message ?? "").toLowerCase();
  return (
    msg.includes("http ") ||
    msg.includes("cloudflare") ||
    msg.includes("anti-bot") ||
    msg.includes("timed out") ||
    msg.includes("not fetched")
  );
}

const LIMIT_OPTIONS = [
  { value: 50, label: "50 / company (Fast)" },
  { value: 100, label: "100 / company" },
  { value: 250, label: "250 / company (Default)" },
  { value: 500, label: "500 / company (Max)" },
  { value: 0, label: "All active on portals" },
] as const;

const PAGE_SIZE = 50;

function StatusBadge({ status }: { status: CompanyTelemetry["status"] }) {
  if (status === "success") {
    return (
      <Badge variant="emerald">
        <CheckCircle2 className="h-3 w-3" />
        Success
      </Badge>
    );
  }
  if (status === "partial") {
    return (
      <Badge variant="amber">
        <Clock className="h-3 w-3" />
        Partial
      </Badge>
    );
  }
  return (
    <Badge variant="rose">
      <AlertCircle className="h-3 w-3" />
      Error
    </Badge>
  );
}

export default function IngestConsolePage() {
  const { authFetch } = useAuth();
  const { pushToast } = useToast();

  const [payload, setPayload] = useState<IngestResultPayload | null>(null);
  const [directory, setDirectory] = useState<SupportedCompanyOut[]>([]);
  const [loadingPreview, setLoadingPreview] = useState(true);
  const [isFetchingLive, setIsFetchingLive] = useState(false);
  const [syncingSlug, setSyncingSlug] = useState<string | null>(null);
  const [elapsedMs, setElapsedMs] = useState(0);
  const [limitPerCompany, setLimitPerCompany] = useState<number>(250);
  const [telemetryFilter, setTelemetryFilter] = useState<TelemetryFilter>("all");
  const [activeTab, setActiveTab] = useState<string>("All");
  const [searchQuery, setSearchQuery] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetch(apiUrl("/api/v1/referrer/companies"))
      .then((res) => (res.ok ? res.json() : null))
      .then((data: SupportedCompanyOut[] | null) => {
        if (active && Array.isArray(data)) setDirectory(data);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    async function loadPreview() {
      try {
        const res = await authFetch("/api/v1/ingest/preview");
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err?.detail || `Preview failed with HTTP ${res.status}`);
        }
        const data: IngestResultPayload = await res.json();
        if (active) {
          setPayload(data);
          setErrorBanner(null);
        }
      } catch (err) {
        if (active) {
          setErrorBanner(
            err instanceof Error
              ? err.message
              : "Could not connect to FastAPI backend."
          );
        }
      } finally {
        if (active) setLoadingPreview(false);
      }
    }
    loadPreview();
    return () => {
      active = false;
    };
  }, [authFetch]);

  useEffect(() => {
    if (!isFetchingLive) return;
    const started = performance.now();
    setElapsedMs(0);
    const id = window.setInterval(() => {
      setElapsedMs(Math.floor(performance.now() - started));
    }, 100);
    return () => window.clearInterval(id);
  }, [isFetchingLive]);

  useEffect(() => {
    setCurrentPage(1);
  }, [activeTab, searchQuery, payload?.last_run_at]);

  async function handleFetchLive(companySlug?: string) {
    setIsFetchingLive(true);
    setSyncingSlug(companySlug ?? "__all__");
    setErrorBanner(null);
    try {
      const qs = new URLSearchParams({
        limit_per_company: String(limitPerCompany),
      });
      if (companySlug) {
        qs.set("company_slug", companySlug);
      }
      const res = await authFetch(`/api/v1/ingest/run?${qs.toString()}`, {
        method: "POST",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Ingestion run failed with HTTP ${res.status}`);
      }
      const data: IngestResultPayload = await res.json();
      setPayload(data);
      pushToast({
        type: "success",
        title: companySlug ? "Company Sync Complete" : "Live Ingestion Complete",
        description: `Cached ${data.total_jobs.toLocaleString()} jobs (${data.sync_summary?.total_active.toLocaleString() ?? 0} active in PostgreSQL).`,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Live fetch failed.";
      setErrorBanner(msg);
      pushToast({
        type: "error",
        title: "Sync Failed",
        description: msg,
      });
    } finally {
      setIsFetchingLive(false);
      setSyncingSlug(null);
    }
  }

  function handleDownloadJson() {
    if (!payload) return;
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
  }

  const telemetryByCompany = useMemo(() => {
    const map = new Map<string, CompanyTelemetry>();
    for (const item of payload?.telemetry ?? []) {
      map.set(item.company, item);
    }
    return map;
  }, [payload]);

  const companyEntries = useMemo(() => {
    if (directory.length > 0) {
      return directory.map((d) => ({
        name: d.name,
        slug: d.slug,
        logoUrl: d.logo_url,
        careerPortalUrl: d.career_portal_url,
      }));
    }
    return (payload?.telemetry ?? []).map((t) => ({
      name: t.company,
      slug: t.company.toLowerCase().replace(/\s+/g, "-"),
      logoUrl: undefined,
      careerPortalUrl: undefined,
    }));
  }, [directory, payload]);

  const syncedSuccessCount = useMemo(
    () =>
      companyEntries.filter(
        (c) => telemetryByCompany.get(c.name)?.status === "success"
      ).length,
    [companyEntries, telemetryByCompany]
  );

  const zeroOpeningsCount = useMemo(
    () =>
      companyEntries.filter((c) => {
        const t = telemetryByCompany.get(c.name);
        return t?.status === "partial" && !isAttentionTelemetry(t);
      }).length,
    [companyEntries, telemetryByCompany]
  );

  const attentionCount = useMemo(
    () =>
      companyEntries.filter((c) =>
        isAttentionTelemetry(telemetryByCompany.get(c.name))
      ).length,
    [companyEntries, telemetryByCompany]
  );

  const visibleCompanyEntries = useMemo(() => {
    if (telemetryFilter === "all") return companyEntries;
    if (telemetryFilter === "success") {
      return companyEntries.filter(
        (c) => telemetryByCompany.get(c.name)?.status === "success"
      );
    }
    if (telemetryFilter === "empty") {
      return companyEntries.filter((c) => {
        const t = telemetryByCompany.get(c.name);
        return t?.status === "partial" && !isAttentionTelemetry(t);
      });
    }
    return companyEntries.filter((c) =>
      isAttentionTelemetry(telemetryByCompany.get(c.name))
    );
  }, [companyEntries, telemetryByCompany, telemetryFilter]);

  const companyCounts = useMemo(() => {
    const counts: Record<string, number> = { All: payload?.jobs.length ?? 0 };
    for (const c of companyEntries) {
      counts[c.name] = 0;
    }
    for (const job of payload?.jobs ?? []) {
      counts[job.company_name] = (counts[job.company_name] ?? 0) + 1;
    }
    return counts;
  }, [payload, companyEntries]);

  const totalPortalOpenings = useMemo(() => {
    let sum = 0;
    let hasAny = false;
    for (const item of payload?.telemetry ?? []) {
      if (typeof item.total_available === "number") {
        sum += item.total_available;
        hasAny = true;
      }
    }
    return hasAny ? sum : null;
  }, [payload]);

  const filteredJobs = useMemo(() => {
    const allJobs = payload?.jobs ?? [];
    const byTab =
      activeTab === "All"
        ? allJobs
        : allJobs.filter((job) => job.company_name === activeTab);

    const q = searchQuery.trim().toLowerCase();
    if (!q) return byTab;

    return byTab.filter((job) => {
      return (
        job.title.toLowerCase().includes(q) ||
        job.external_job_id.toLowerCase().includes(q) ||
        (job.normalized_role ?? "").toLowerCase().includes(q) ||
        job.locations.some((loc) => loc.toLowerCase().includes(q)) ||
        job.skills.some((skill) => skill.toLowerCase().includes(q))
      );
    });
  }, [payload, activeTab, searchQuery]);

  const totalPages = Math.max(1, Math.ceil(filteredJobs.length / PAGE_SIZE));
  const safePage = Math.min(currentPage, totalPages);
  const paginatedJobs = useMemo(() => {
    const start = (safePage - 1) * PAGE_SIZE;
    return filteredJobs.slice(start, start + PAGE_SIZE);
  }, [filteredJobs, safePage]);

  const formattedLastRun = useMemo(() => {
    if (!payload?.last_run_at) return "Not fetched yet";
    const dt = new Date(payload.last_run_at);
    return Number.isNaN(dt.getTime()) ? payload.last_run_at : dt.toLocaleString();
  }, [payload?.last_run_at]);

  const syncSummary = payload?.sync_summary;

  return (
    <div className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      {/* Control Header */}
      <Card padding="lg" className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h1 className="font-heading text-xl font-extrabold text-slate-950 sm:text-2xl">
            Admin Job Ingestion &amp; PostgreSQL Sync
          </h1>
          <p className="mt-1 text-xs text-slate-500">
            Last synced:{" "}
            <span className="font-medium text-slate-700">{formattedLastRun}</span> •
            Batch fetched:{" "}
            <span className="font-mono font-bold text-slate-900 tabular-nums">
              {(payload?.total_jobs ?? 0).toLocaleString()}
            </span>
            {totalPortalOpenings !== null && (
              <>
                {" "}
                of{" "}
                <span className="font-mono font-semibold text-slate-700 tabular-nums">
                  {totalPortalOpenings.toLocaleString()}
                </span>{" "}
                active on portals
              </>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            aria-label="Fetch limit per company"
            value={limitPerCompany}
            onChange={(e) => setLimitPerCompany(Number(e.target.value))}
            disabled={isFetchingLive}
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
            onClick={() => handleFetchLive()}
            disabled={isFetchingLive}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-70"
          >
            {syncingSlug === "__all__" ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Syncing... (
                <span className="font-mono tabular-nums">
                  {(elapsedMs / 1000).toFixed(1)}s
                </span>
                )
              </>
            ) : (
              <>
                <RefreshCw className="h-4 w-4" />
                Sync All {companyEntries.length} Companies
              </>
            )}
          </button>

          <button
            type="button"
            onClick={handleDownloadJson}
            disabled={!payload || payload.jobs.length === 0}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <Download className="h-4 w-4" />
            JSON
          </button>
        </div>
      </Card>

      {/* PostgreSQL Sync Summary Banner */}
      {syncSummary && (
        <div
          className={`flex flex-wrap items-center justify-between gap-3 rounded-2xl border px-5 py-3.5 text-sm ${
            syncSummary.persisted_to_db
              ? "border-emerald-200 bg-emerald-50 text-emerald-950"
              : "border-rose-200 bg-rose-50 text-rose-800"
          }`}
        >
          <div className="flex items-center gap-2 font-semibold">
            <Database className="h-4 w-4" />
            {syncSummary.persisted_to_db
              ? "PostgreSQL Upsert Complete"
              : `PostgreSQL Error: ${syncSummary.db_error}`}
          </div>
          {syncSummary.persisted_to_db && (
            <div className="flex flex-wrap gap-2 font-mono text-xs font-bold tabular-nums">
              <Badge variant="emerald">Inserted: {syncSummary.inserted}</Badge>
              <Badge variant="indigo">Updated: {syncSummary.updated}</Badge>
              {syncSummary.marked_inactive > 0 && (
                <Badge variant="amber">
                  Inactive: {syncSummary.marked_inactive}
                </Badge>
              )}
              <Badge variant="slate">Total Active: {syncSummary.total_active}</Badge>
            </div>
          )}
        </div>
      )}

      {errorBanner && (
        <div className="flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorBanner}</span>
        </div>
      )}

      {/* Status Filter Bar + Live Progress */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setTelemetryFilter("all")}
            className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
              telemetryFilter === "all"
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            All ({companyEntries.length})
          </button>
          <button
            type="button"
            onClick={() => setTelemetryFilter("success")}
            className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
              telemetryFilter === "success"
                ? "bg-emerald-600 text-white"
                : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            With India Jobs ({syncedSuccessCount})
          </button>
          <button
            type="button"
            onClick={() => setTelemetryFilter("empty")}
            className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
              telemetryFilter === "empty"
                ? "bg-slate-700 text-white"
                : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            0 India Openings ({zeroOpeningsCount})
          </button>
          <button
            type="button"
            onClick={() => setTelemetryFilter("attention")}
            className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
              telemetryFilter === "attention"
                ? "bg-amber-600 text-white"
                : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            Needs Attention ({attentionCount})
          </button>
        </div>

        <Badge variant="indigo" className="font-mono text-xs font-bold tabular-nums">
          Synced {syncedSuccessCount} / {companyEntries.length}
        </Badge>
      </div>

      {/* Scoped Company Status Grid */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5">
        {visibleCompanyEntries.map((entry) => {
          const company = entry.name;
          const t = telemetryByCompany.get(company) ?? {
            company,
            status: "partial" as const,
            jobs_fetched: 0,
            total_available: null,
            latency_ms: 0,
            error_message: loadingPreview ? "Loading..." : "Not fetched yet",
          };
          const isRowSyncing = syncingSlug === entry.slug || syncingSlug === "__all__";

          return (
            <Card key={entry.slug} padding="sm" className="flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between gap-1.5">
                  <div className="flex min-w-0 items-center gap-2">
                    <CompanyLogo
                      companyName={company}
                      logoUrl={entry.logoUrl}
                      size="sm"
                    />
                    <span className="truncate text-xs font-bold text-slate-900">
                      {company}
                    </span>
                  </div>
                  <StatusBadge status={t.status} />
                </div>

                <div className="mt-3 flex items-baseline justify-between">
                  <div>
                    <p className="font-mono text-xl font-extrabold text-slate-950 tabular-nums">
                      {t.jobs_fetched.toLocaleString()}
                    </p>
                    <p className="text-[10px] text-slate-500 tabular-nums">
                      {typeof t.total_available === "number"
                        ? `of ${t.total_available.toLocaleString()} active`
                        : "India openings"}
                    </p>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <div className="flex items-center gap-1">
                      {entry.careerPortalUrl && (
                        <a
                          href={entry.careerPortalUrl}
                          target="_blank"
                          rel="noreferrer"
                          title={`Open ${company} Jobs URL`}
                          className="inline-flex items-center gap-0.5 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-slate-600 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
                        >
                          Jobs
                          <ArrowUpRight className="h-3 w-3" />
                        </a>
                      )}
                      <button
                        type="button"
                        disabled={isFetchingLive}
                        onClick={() => handleFetchLive(entry.slug)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-semibold text-slate-700 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-50"
                      >
                        {isRowSyncing ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <RefreshCw className="h-3 w-3" />
                        )}
                        Sync
                      </button>
                    </div>
                    <span className="font-mono text-[10px] text-slate-400 tabular-nums">
                      {t.latency_ms} ms
                    </span>
                  </div>
                </div>
              </div>

              {t.error_message && (
                <p
                  title={t.error_message}
                  className={`mt-2.5 line-clamp-2 rounded-lg px-2 py-1 text-[10px] ${
                    t.status === "error"
                      ? "bg-rose-50 text-rose-700"
                      : "bg-slate-50 text-slate-500"
                  }`}
                >
                  {t.error_message}
                </p>
              )}
            </Card>
          );
        })}
      </div>

      {/* Verification Table */}
      <Card padding="none" className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-200 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter table by company"
              value={activeTab}
              onChange={(e) => setActiveTab(e.target.value)}
              className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 focus:border-indigo-500 focus:bg-white focus:outline-none"
            >
              <option value="All">
                All Companies ({(companyCounts.All ?? 0).toLocaleString()})
              </option>
              {companyEntries.map((entry) => (
                <option key={entry.slug} value={entry.name}>
                  {entry.name} ({(companyCounts[entry.name] ?? 0).toLocaleString()})
                </option>
              ))}
            </select>
            {activeTab !== "All" && (
              <button
                type="button"
                onClick={() => setActiveTab("All")}
                className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-200"
              >
                Show All
              </button>
            )}
          </div>

          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter title, role, city, skill..."
              className="w-full rounded-xl border border-slate-200 bg-slate-50 py-1.5 pr-3 pl-9 text-sm text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-bold tracking-wider text-slate-500 uppercase">
              <tr>
                <th className="px-5 py-3">Company</th>
                <th className="px-4 py-3">Title &amp; Role</th>
                <th className="px-4 py-3">Required Years</th>
                <th className="px-4 py-3">Locations</th>
                <th className="px-4 py-3">Workplace</th>
                <th className="px-4 py-3">Skills</th>
                <th className="px-4 py-3">Posted</th>
                <th className="px-5 py-3 text-right">Verify</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loadingPreview ? (
                <tr>
                  <td colSpan={8} className="px-6 py-12 text-center text-slate-500">
                    Loading cached ingestion preview...
                  </td>
                </tr>
              ) : paginatedJobs.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-6 py-14 text-center text-slate-500">
                    No jobs match the selected filter.
                  </td>
                </tr>
              ) : (
                paginatedJobs.map((job) => {
                  const expText = job.experience_label ?? job.experience_range;
                  return (
                    <tr
                      key={`${job.company_name}-${job.external_job_id}`}
                      className="transition hover:bg-slate-50/80"
                    >
                      <td className="px-5 py-3.5 whitespace-nowrap align-top">
                        <div className="flex items-center gap-2">
                          <CompanyLogo companyName={job.company_name} size="sm" />
                          <span className="text-xs font-bold text-slate-900">
                            {job.company_name}
                          </span>
                        </div>
                      </td>

                      <td className="max-w-xs px-4 py-3.5 align-top">
                        <div className="font-semibold text-slate-900">
                          {job.title}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
                          <span className="font-mono">#{job.external_job_id}</span>
                          {job.normalized_role && (
                            <Badge variant="neutral" className="py-0 text-[10px]">
                              {job.normalized_role}
                            </Badge>
                          )}
                        </div>
                      </td>

                      <td className="px-4 py-3.5 whitespace-nowrap align-top">
                        {expText ? (
                          <Badge variant="amber" className="font-mono tabular-nums">
                            {expText}
                          </Badge>
                        ) : (
                          <span className="text-xs text-slate-400">—</span>
                        )}
                      </td>

                      <td className="max-w-xs px-4 py-3.5 align-top">
                        <div className="flex flex-wrap gap-1">
                          {(job.city_names?.length
                            ? job.city_names
                            : job.locations
                          ).map((loc) => (
                            <span
                              key={loc}
                              className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-700"
                            >
                              <MapPin className="h-3 w-3 text-slate-400" />
                              {loc}
                            </span>
                          ))}
                        </div>
                      </td>

                      <td className="px-4 py-3.5 whitespace-nowrap align-top">
                        <Badge variant="neutral">{job.workplace_type}</Badge>
                      </td>

                      <td className="max-w-xs px-4 py-3.5 align-top">
                        <div className="flex flex-wrap gap-1">
                          {job.skills.slice(0, 4).map((skill) => (
                            <Badge key={skill} variant="indigo" className="rounded-md">
                              {skill}
                            </Badge>
                          ))}
                          {job.skills.length > 4 && (
                            <span className="text-[11px] text-slate-400">
                              +{job.skills.length - 4}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="px-4 py-3.5 font-mono text-xs whitespace-nowrap text-slate-600 tabular-nums align-top">
                        {job.posted_at ?? "—"}
                      </td>

                      <td className="px-5 py-3.5 text-right whitespace-nowrap align-top">
                        <a
                          href={job.apply_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
                        >
                          Verify
                          <ArrowUpRight className="h-3.5 w-3.5" />
                        </a>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {filteredJobs.length > PAGE_SIZE && (
          <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50/70 px-5 py-3 text-xs text-slate-600">
            <div className="tabular-nums">
              Showing {((safePage - 1) * PAGE_SIZE + 1).toLocaleString()}–
              {Math.min(safePage * PAGE_SIZE, filteredJobs.length).toLocaleString()}{" "}
              of {filteredJobs.length.toLocaleString()} jobs
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                disabled={safePage <= 1}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-semibold text-slate-700 disabled:opacity-45"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Prev
              </button>
              <span className="font-mono font-semibold tabular-nums">
                {safePage} / {totalPages}
              </span>
              <button
                type="button"
                onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                disabled={safePage >= totalPages}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-semibold text-slate-700 disabled:opacity-45"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
