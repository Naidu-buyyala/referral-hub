import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  BadgeCheck,
  Briefcase,
  Building2,
  Calendar,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  IndianRupee,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  UploadCloud,
  Wallet,
  XCircle,
} from "lucide-react";
import {
  Badge,
  Card,
  CompanyLogo,
  EmptyState,
  Modal,
  SkeletonCard,
  useToast,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { apiUrl } from "../services/apiBase";
import type {
  AdminCompanyDemandItem,
  AdminPayoutBatchSummary,
  AdminProofQueueItem,
  CompanyInsightOut,
  JobCardOut,
  SettleBatchResponse,
} from "../types/job";

interface AdminOverview {
  active_india_jobs_count: number;
  active_walkins_count?: number;
  total_companies: number;
  active_companies_count: number;
  open_escrow_requests: number;
  pending_referrer_verifications: number;
  pending_proofs_count: number;
  saturday_payout_batch_total_inr: number;
  ingestion_scope: "top_25" | "all_india" | string;
  last_run_at: string | null;
}

interface AdminCompanyRow {
  id?: string | null;
  slug: string;
  name: string;
  tier: string;
  ats_type: string;
  ats_slug?: string | null;
  ats_board_token: string | null;
  careers_url: string;
  corporate_domains: string[];
  active: boolean;
  brand_color: string;
  logo_url: string | null;
  last_synced_at: string | null;
  last_sync_status?: string | null;
  last_sync_message?: string | null;
  active_job_count: number;
  fetched: number;
  india_matched: number;
  new_inserted: number;
  updated: number;
  skipped_unchanged: number;
  archived: number;
  sync_status: string;
  latency_ms: number;
  error_message: string | null;
}

interface AdminReferrerRow {
  id: string;
  user_id: string;
  full_name: string;
  account_email: string;
  company_name: string;
  company_slug: string;
  work_email: string;
  work_email_verified: boolean;
  department_or_title: string | null;
  employee_tenure_years: number | null;
  verification_status: string;
  upi_id: string | null;
  verified_at: string | null;
}

type AdminTab = "ingestion" | "walkins" | "operations";

interface DiscoveredWebsiteTelemetry {
  domain: string;
  sample_url: string;
  source_type: string;
  tier_used?: string;
  status: string;
  drives_found: number;
}

interface WalkinScoutAgentStatus {
  agent_name: string;
  mode?: string;
  status: "idle" | "running" | "completed" | "failed" | string;
  city_scope: string;
  gemini_configured?: boolean;
  playwright_available?: boolean;
  discovered_websites?: DiscoveredWebsiteTelemetry[];
  queries_run: number;
  queries_total: number;
  pages_paginated?: number;
  full_descriptions_read?: number;
  multi_role_drives_expanded?: number;
  auto_published_count: number;
  pending_review_count: number;
  rejected_expired_count: number;
  rejected_invalid_count: number;
  elapsed_seconds: number;
  logs: string[];
  last_error?: string | null;
  approved_walkins_db?: number;
  pending_review_db?: number;
}

interface ParsedWalkinPreview {
  company_name: string;
  title: string;
  min_experience_years: number;
  max_experience_years: number | null;
  experience_label: string | null;
  walkin_date: string;
  walkin_time_slot: string;
  walkin_venue: string;
  walkin_city: string;
  walkin_poc_details: string | null;
  walkin_documents_required: string[];
  source_url: string | null;
}
type AtsTypeOption =
  | "auto"
  | "greenhouse"
  | "lever"
  | "ashby"
  | "smartrecruiters"
  | "workday"
  | "amazon"
  | "workable"
  | "manual"
  | "ai_scout";

const ATS_TYPE_LABELS: Record<AtsTypeOption, string> = {
  auto: "Auto-Detect from URL",
  greenhouse: "Greenhouse",
  lever: "Lever",
  smartrecruiters: "SmartRecruiters",
  ashby: "Ashby",
  workday: "Workday",
  amazon: "Amazon Jobs",
  workable: "Workable",
  manual: "Manual",
  ai_scout: "AI Scout",
};

function detectAtsPreview(rawUrl: string): { atsType: string; atsSlug: string } {
  const trimmed = rawUrl.trim();
  if (!trimmed) return { atsType: "manual", atsSlug: "" };
  try {
    const u = new URL(trimmed.includes("://") ? trimmed : `https://${trimmed}`);
    const host = u.hostname.toLowerCase();
    const parts = u.pathname.split("/").filter(Boolean);
    if (host.includes("greenhouse.io")) {
      const forParam = u.searchParams.get("for");
      const slug = forParam || (parts[0] && !["embed", "v1", "boards"].includes(parts[0]) ? parts[0] : "");
      return { atsType: "greenhouse", atsSlug: slug };
    }
    if (host.includes("lever.co")) {
      return { atsType: "lever", atsSlug: parts[0] || "" };
    }
    if (host.includes("smartrecruiters.com")) {
      const slug = parts[0]?.toLowerCase() === "companies" ? parts[1] || "" : parts[0] || "";
      return { atsType: "smartrecruiters", atsSlug: slug };
    }
    if (host.includes("ashbyhq.com")) {
      return { atsType: "ashby", atsSlug: parts[0] || "" };
    }
    if (host.includes("myworkdayjobs.com")) {
      const tenant = host.split(".")[0] || "";
      const nonLocale = parts.filter((p) => !/^[a-z]{2}(?:-[A-Za-z]{2})?$/.test(p));
      const site = nonLocale[0] || "";
      return { atsType: "workday", atsSlug: tenant && site ? `${tenant}/${site}` : tenant };
    }
    if (host.includes("amazon.jobs")) {
      return { atsType: "amazon", atsSlug: "amazon" };
    }
  } catch {
    return { atsType: "manual", atsSlug: "" };
  }
  return { atsType: "manual", atsSlug: "" };
}

function slugifyName(val: string): string {
  return val
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

function getAtsJsonUrl(atsType: string, token: string | null, careersUrl?: string): string | null {
  if (atsType === "amazon") {
    return "https://www.amazon.jobs/en/search.json?country=IND&result_limit=100";
  }
  if (!token) return null;
  if (atsType === "greenhouse") {
    return `https://boards-api.greenhouse.io/v1/boards/${token}/jobs?content=true`;
  }
  if (atsType === "lever") {
    return `https://api.lever.co/v0/postings/${token}?mode=json`;
  }
  if (atsType === "ashby") {
    return `https://api.ashbyhq.com/posting-api/job-board/${token}`;
  }
  if (atsType === "smartrecruiters") {
    return `https://api.smartrecruiters.com/v1/companies/${token}/postings`;
  }
  if (atsType === "workable") {
    return `https://apply.workable.com/api/v1/widget/accounts/${token}`;
  }
  if (atsType === "workday" && careersUrl && careersUrl.includes("myworkdayjobs.com")) {
    try {
      const u = new URL(careersUrl);
      const parts = token.split("/");
      if (parts.length >= 2) {
        return `https://${u.hostname}/wday/cxs/${parts[0]}/${parts[1]}/jobs`;
      }
    } catch {
      return null;
    }
  }
  return null;
}

export default function AdminDashboardPage() {
  const { authFetch } = useAuth();
  const { pushToast } = useToast();

  const [activeTab, setActiveTab] = useState<AdminTab>("ingestion");
  const [loading, setLoading] = useState(true);

  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [companies, setCompanies] = useState<AdminCompanyRow[]>([]);
  const [companiesTotal, setCompaniesTotal] = useState(0);
  const [companyOffset, setCompanyOffset] = useState(0);
  const companyPageLimit = 50;
  const [scope, setScope] = useState<"top_25" | "all_india">("all_india");
  const [companySearch, setCompanySearch] = useState("");
  const [debouncedCompanySearch, setDebouncedCompanySearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "paused">("all");
  const [hasActiveJobsOnly, setHasActiveJobsOnly] = useState(false);

  const [syncingAll, setSyncingAll] = useState(false);
  const [syncingSlug, setSyncingSlug] = useState<string | null>(null);
  const [syncProgress, setSyncProgress] = useState<{
    status: string;
    companies_processed: number;
    total_companies: number;
    jobs_fetched: number;
    jobs_upserted: number;
    elapsed_seconds: number;
    last_error?: string | null;
  } | null>(null);
  const [runningCleanup, setRunningCleanup] = useState(false);
  const [togglingSlug, setTogglingSlug] = useState<string | null>(null);
  const [updatingScope, setUpdatingScope] = useState(false);

  // Bulk Import Modal (Jobs & Companies)
  const [bulkModalOpen, setBulkModalOpen] = useState(false);
  const [bulkFile, setBulkFile] = useState<File | null>(null);
  const [importingBulk, setImportingBulk] = useState(false);
  const [bulkCompaniesModalOpen, setBulkCompaniesModalOpen] = useState(false);
  const [bulkCompaniesFile, setBulkCompaniesFile] = useState<File | null>(null);
  const [bulkCompaniesText, setBulkCompaniesText] = useState("");
  const [bulkCompaniesTriggerSync, setBulkCompaniesTriggerSync] = useState(false);
  const [importingBulkCompanies, setImportingBulkCompanies] = useState(false);

  // Add Company (Auto-Detect ATS) Card & Modal
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [quickCompanyName, setQuickCompanyName] = useState("");
  const [quickCareersUrl, setQuickCareersUrl] = useState("");
  const [quickAtsTypeOverride, setQuickAtsTypeOverride] = useState<AtsTypeOption>("auto");
  const [quickAtsSlugOverride, setQuickAtsSlugOverride] = useState("");
  const [savingAndSyncingQuick, setSavingAndSyncingQuick] = useState(false);
  const [newName, setNewName] = useState("");
  const [newSlug, setNewSlug] = useState("");
  const [slugEdited, setSlugEdited] = useState(false);
  const [newAtsType, setNewAtsType] = useState<AtsTypeOption>("auto");
  const [newBoardToken, setNewBoardToken] = useState("");
  const [newCareersUrl, setNewCareersUrl] = useState("");
  const [newDomains, setNewDomains] = useState("");
  const [newTier, setNewTier] = useState<"top_25" | "all_india">("all_india");
  const [newBrandColor, setNewBrandColor] = useState("#4F46E5");
  const [savingCompany, setSavingCompany] = useState(false);

  // Post Walk-in Drive Modal
  const [walkinModalOpen, setWalkinModalOpen] = useState(false);
  const [walkinCompanyName, setWalkinCompanyName] = useState("");
  const [walkinTitle, setWalkinTitle] = useState("");
  const [walkinExpRange, setWalkinExpRange] = useState("2-5 yrs");
  const [walkinDate, setWalkinDate] = useState("");
  const [walkinTimeSlot, setWalkinTimeSlot] = useState("10:00 AM - 2:00 PM IST");
  const [walkinCity, setWalkinCity] = useState("Bengaluru");
  const [walkinVenue, setWalkinVenue] = useState("");
  const [walkinPoc, setWalkinPoc] = useState("");
  const [walkinDocs, setWalkinDocs] = useState(
    "Updated Resume (2 hard copies)\nGovernment Photo ID (Aadhaar / PAN / Passport)\nLast 3 Months Payslips"
  );
  const [walkinApplyUrl, setWalkinApplyUrl] = useState("");
  const [walkinSourceUrl, setWalkinSourceUrl] = useState("");
  const [savingWalkin, setSavingWalkin] = useState(false);

  // Walk-in Scout & LinkedIn AI Extractor
  const [walkinDrives, setWalkinDrives] = useState<JobCardOut[]>([]);
  const [walkinReviewFilter, setWalkinReviewFilter] = useState<"all" | "pending_review" | "approved">("all");
  const [agentCity, setAgentCity] = useState<string>("all_india");
  const [runningAgent, setRunningAgent] = useState(false);
  const [agentStatus, setAgentStatus] = useState<WalkinScoutAgentStatus | null>(null);
  const [syncingWalkins, setSyncingWalkins] = useState(false);
  const [walkinSyncProgress, setWalkinSyncProgress] = useState<Record<string, any> | null>(null);
  const [approvingWalkinId, setApprovingWalkinId] = useState<string | null>(null);
  const [deletingWalkinId, setDeletingWalkinId] = useState<string | null>(null);
  const [editingWalkinDrive, setEditingWalkinDrive] = useState<JobCardOut | null>(null);
  const [editWalkinTitle, setEditWalkinTitle] = useState("");
  const [editWalkinDate, setEditWalkinDate] = useState("");
  const [editWalkinTimeSlot, setEditWalkinTimeSlot] = useState("");
  const [editWalkinCity, setEditWalkinCity] = useState("");
  const [editWalkinVenue, setEditWalkinVenue] = useState("");
  const [editWalkinPoc, setEditWalkinPoc] = useState("");
  const [editWalkinExpMin, setEditWalkinExpMin] = useState("0");
  const [editWalkinExpMax, setEditWalkinExpMax] = useState("");
  const [editWalkinSourceUrl, setEditWalkinSourceUrl] = useState("");
  const [savingWalkinEdit, setSavingWalkinEdit] = useState(false);
  const [linkedinModalOpen, setLinkedinModalOpen] = useState(false);
  const [linkedinRawText, setLinkedinRawText] = useState("");
  const [linkedinPostUrl, setLinkedinPostUrl] = useState("");
  const [parsingLinkedin, setParsingLinkedin] = useState(false);
  const [parsedPreview, setParsedPreview] = useState<ParsedWalkinPreview | null>(null);
  const [parsedValidationErrors, setParsedValidationErrors] = useState<string[]>([]);
  const [walkinBulkModalOpen, setWalkinBulkModalOpen] = useState(false);
  const [walkinBulkRawText, setWalkinBulkRawText] = useState("");
  const [parsingWalkinBulk, setParsingWalkinBulk] = useState(false);
  const [walkinBulkResult, setWalkinBulkResult] = useState<{
    total_posts_detected: number;
    valid_published: number;
    new_inserted: number;
    updated: number;
    skipped_count: number;
    rejection_reasons: string[];
  } | null>(null);

  // Tab 2: Referrer Verifications, Proofs, Saturday Payouts
  const [referrers, setReferrers] = useState<AdminReferrerRow[]>([]);
  const [companyDemand, setCompanyDemand] = useState<AdminCompanyDemandItem[]>([]);
  const [actingReferrerId, setActingReferrerId] = useState<string | null>(null);
  const [proofs, setProofs] = useState<AdminProofQueueItem[]>([]);
  const [batches, setBatches] = useState<AdminPayoutBatchSummary[]>([]);
  const [actingProofId, setActingProofId] = useState<string | null>(null);
  const [rejectingProof, setRejectingProof] = useState<AdminProofQueueItem | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [settlingDate, setSettlingDate] = useState<string | null>(null);
  const [insightsModeration, setInsightsModeration] = useState<CompanyInsightOut[]>([]);
  const [deletingInsightId, setDeletingInsightId] = useState<number | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => {
      setDebouncedCompanySearch(companySearch.trim());
      setCompanyOffset(0);
    }, 280);
    return () => window.clearTimeout(t);
  }, [companySearch]);

  const loadCompaniesPage = useCallback(async () => {
    const qs = new URLSearchParams({
      status_filter: statusFilter,
      has_active_jobs: String(hasActiveJobsOnly),
      limit: String(companyPageLimit),
      offset: String(companyOffset),
    });
    if (debouncedCompanySearch) qs.set("search", debouncedCompanySearch);
    const compRes = await authFetch(`/api/v1/admin/companies?${qs.toString()}`);
    if (compRes.ok) {
      const data = await compRes.json();
      setCompanies(data.companies ?? []);
      setCompaniesTotal(data.total ?? (data.companies?.length ?? 0));
      if (data.ingestion_scope === "all_india" || data.ingestion_scope === "top_25") {
        setScope(data.ingestion_scope);
      }
    }
  }, [authFetch, debouncedCompanySearch, statusFilter, hasActiveJobsOnly, companyOffset]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [ovRes, refRes, proofRes, batchRes, statusRes, walkinRes, walkinStatusRes, agentStatusRes, demandRes, insightsRes] = await Promise.all([
        authFetch("/api/v1/admin/overview"),
        authFetch("/api/v1/admin/referrers"),
        authFetch("/api/v1/admin/proofs?status=all"),
        authFetch("/api/v1/admin/payouts/batches"),
        authFetch("/api/v1/admin/sync-status"),
        authFetch("/api/v1/admin/walkin-drives"),
        authFetch("/api/v1/admin/walkin-sync-status"),
        authFetch("/api/v1/admin/agents/walkin-scout-status"),
        authFetch("/api/v1/admin/company-demand"),
        authFetch("/api/v1/admin/insights?limit=50"),
      ]);

      if (ovRes.ok) {
        const ov: AdminOverview = await ovRes.json();
        setOverview(ov);
        if (ov.ingestion_scope === "all_india" || ov.ingestion_scope === "top_25") {
          setScope(ov.ingestion_scope);
        }
      }
      await loadCompaniesPage();
      if (refRes.ok) setReferrers(await refRes.json());
      if (proofRes.ok) setProofs(await proofRes.json());
      if (batchRes.ok) setBatches(await batchRes.json());
      if (walkinRes.ok) setWalkinDrives(await walkinRes.json());
      if (demandRes.ok) setCompanyDemand(await demandRes.json());
      if (insightsRes.ok) setInsightsModeration(await insightsRes.json());
      if (statusRes.ok) {
        const st = await statusRes.json();
        setSyncProgress(st);
        if (st.status === "running") setSyncingAll(true);
      }
      if (walkinStatusRes.ok) {
        const wst = await walkinStatusRes.json();
        setWalkinSyncProgress(wst);
        if (wst.status === "running") setSyncingWalkins(true);
      }
      if (agentStatusRes.ok) {
        const ast: WalkinScoutAgentStatus = await agentStatusRes.json();
        setAgentStatus(ast);
        if (ast.status === "running") setRunningAgent(true);
      }
    } finally {
      setLoading(false);
    }
  }, [authFetch, loadCompaniesPage]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (!syncingAll) return;
    let active = true;
    const timer = window.setInterval(async () => {
      try {
        const res = await authFetch("/api/v1/admin/sync-status");
        if (!res.ok || !active) return;
        const st = await res.json();
        setSyncProgress(st);
        if (st.status === "completed" || st.status === "failed") {
          setSyncingAll(false);
          window.clearInterval(timer);
          if (st.status === "completed") {
            pushToast({
              type: "success",
              title: "India-Wide Sync Complete",
              description: `Processed ${st.companies_processed} companies, upserted ${st.jobs_upserted} roles in ${st.elapsed_seconds}s.`,
            });
          } else if (st.last_error) {
            pushToast({
              type: "error",
              title: "Sync Completed with Error",
              description: st.last_error,
            });
          }
          loadAll();
        }
      } catch {
        // ignore transient poll failures
      }
    }, 1500);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [syncingAll, authFetch, loadAll, pushToast]);

  useEffect(() => {
    if (!syncingWalkins) return;
    let active = true;
    const timer = window.setInterval(async () => {
      try {
        const res = await authFetch("/api/v1/admin/walkin-sync-status");
        if (!res.ok || !active) return;
        const st = await res.json();
        setWalkinSyncProgress(st);
        if (st.status === "completed" || st.status === "failed") {
          setSyncingWalkins(false);
          window.clearInterval(timer);
          if (st.status === "completed") {
            pushToast({
              type: "success",
              title: "Walk-in Crawler Complete",
              description: `Fetched ${st.fetched ?? 0} raw candidates, parsed ${st.parsed_walkins ?? 0} verified physical drives (inserted ${st.new_inserted ?? 0}, updated ${st.updated ?? 0}) in ${st.elapsed_seconds ?? 0}s.`,
            });
          } else if (st.error) {
            pushToast({
              type: "error",
              title: "Walk-in Sync Failed",
              description: st.error,
            });
          }
          loadAll();
        }
      } catch {
        // ignore transient poll failures
      }
    }, 1500);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [syncingWalkins, authFetch, loadAll, pushToast]);

  useEffect(() => {
    if (!runningAgent) return;
    let active = true;
    const timer = window.setInterval(async () => {
      try {
        const res = await authFetch("/api/v1/admin/agents/walkin-scout-status");
        if (!res.ok || !active) return;
        const st: WalkinScoutAgentStatus = await res.json();
        setAgentStatus(st);
        if (st.status === "completed" || st.status === "failed") {
          setRunningAgent(false);
          window.clearInterval(timer);
          if (st.status === "completed") {
            pushToast({
              type: "success",
              title: "Walk-in Scout Agent Complete",
              description: `Auto-published ${st.auto_published_count}, queued ${st.pending_review_count} for Admin Review (${st.elapsed_seconds}s).`,
            });
          } else if (st.last_error) {
            pushToast({
              type: "error",
              title: "Walk-in Scout Agent Failed",
              description: st.last_error,
            });
          }
          loadAll();
        }
      } catch {
        // ignore transient poll errors
      }
    }, 1500);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [runningAgent, authFetch, loadAll, pushToast]);

  async function handleScopeSwitch(nextScope: "top_25" | "all_india") {
    if (nextScope === scope || updatingScope) return;
    setUpdatingScope(true);
    try {
      const res = await authFetch("/api/v1/admin/settings/scope", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ingestion_scope: nextScope }),
      });
      if (!res.ok) throw new Error("Failed to switch ingestion scope");
      setScope(nextScope);
      pushToast({
        type: "success",
        title: "Ingestion Scope Updated",
        description:
          nextScope === "all_india"
            ? "Active syncs cover All India companies & aggregators."
            : "Active syncs now target the Flagship Tier subset.",
      });
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Scope Update Failed",
        description: err instanceof Error ? err.message : "Could not update scope",
      });
    } finally {
      setUpdatingScope(false);
    }
  }

  async function handleSync(companySlug?: string, companyId?: string | null) {
    if (companySlug) {
      setSyncingSlug(companySlug);
      try {
        const target = companyId || companySlug;
        const res = await authFetch(`/api/v1/admin/companies/${encodeURIComponent(target)}/sync`, {
          method: "POST",
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data?.detail || "Ingestion sync failed");

        if (data.sync_error) {
          pushToast({
            type: "error",
            title: `Sync Warning for ${data.company?.name || companySlug}`,
            description: data.sync_error,
          });
        } else {
          pushToast({
            type: "success",
            title: `Synced ${data.company?.name || companySlug}`,
            description: `+${data.jobs_added ?? 0} added · ${data.jobs_updated ?? 0} updated · ${data.jobs_closed ?? 0} closed (${data.company?.active_job_count ?? 0} active India roles).`,
          });
        }
        await loadAll();
      } catch (err) {
        pushToast({
          type: "error",
          title: "Sync Failed",
          description: err instanceof Error ? err.message : "Unexpected sync error",
        });
      } finally {
        setSyncingSlug(null);
      }
      return;
    }

    setSyncingAll(true);
    try {
      const query = new URLSearchParams({
        limit_per_company: "250",
        scope,
        background: "true",
      });
      const res = await authFetch(`/api/v1/admin/sync-jobs?${query.toString()}`, {
        method: "POST",
      });
      const st = await res.json();
      if (!res.ok) throw new Error(st?.detail || "Failed to queue background sync");
      setSyncProgress(st);
      pushToast({
        type: "info",
        title: "Background Ingestion Started",
        description: `Syncing ${st.total_companies} companies concurrently. Live progress below.`,
      });
    } catch (err) {
      setSyncingAll(false);
      pushToast({
        type: "error",
        title: "Sync Failed",
        description: err instanceof Error ? err.message : "Unexpected sync error",
      });
    }
  }

  async function handleBulkImportSubmit(e: FormEvent) {
    e.preventDefault();
    if (!bulkFile) return;
    setImportingBulk(true);
    try {
      const formData = new FormData();
      formData.append("file", bulkFile);
      const res = await authFetch("/api/v1/admin/import-jobs-bulk", {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Bulk job import failed");
      pushToast({
        type: "success",
        title: "Bulk Job Import Complete",
        description: `Imported ${data.india_matched_imported} India jobs (inserted ${data.sync_summary?.inserted ?? 0}, updated ${data.sync_summary?.updated ?? 0}).`,
      });
      setBulkModalOpen(false);
      setBulkFile(null);
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Bulk Import Failed",
        description: err instanceof Error ? err.message : "Could not import feed",
      });
    } finally {
      setImportingBulk(false);
    }
  }

  async function handleBulkCompaniesSubmit(e: FormEvent) {
    e.preventDefault();
    if (!bulkCompaniesFile && !bulkCompaniesText.trim()) return;
    setImportingBulkCompanies(true);
    try {
      let res: Response;
      if (bulkCompaniesFile) {
        const formData = new FormData();
        formData.append("file", bulkCompaniesFile);
        formData.append("trigger_sync", String(bulkCompaniesTriggerSync));
        res = await authFetch("/api/v1/admin/import-companies-bulk", {
          method: "POST",
          body: formData,
        });
      } else {
        const trimmed = bulkCompaniesText.trim();
        const bodyPayload =
          trimmed.startsWith("[") || trimmed.startsWith("{")
            ? {
                companies: Array.isArray(JSON.parse(trimmed))
                  ? JSON.parse(trimmed)
                  : JSON.parse(trimmed).companies ?? [],
                trigger_sync: bulkCompaniesTriggerSync,
              }
            : {
                csv: trimmed,
                trigger_sync: bulkCompaniesTriggerSync,
              };
        res = await authFetch("/api/v1/admin/import-companies-bulk", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(bodyPayload),
        });
      }
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Bulk company import failed");
      pushToast({
        type: "success",
        title: "Bulk Company Import Complete",
        description: `Added ${data.inserted_registry ?? 0}, updated ${data.updated_registry ?? 0} companies (${data.total_companies_in_db ?? 0} total in DB).`,
      });
      setBulkCompaniesModalOpen(false);
      setBulkCompaniesFile(null);
      setBulkCompaniesText("");
      if (data.sync_started) {
        setSyncingAll(true);
      }
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Bulk Company Import Failed",
        description: err instanceof Error ? err.message : "Could not import companies",
      });
    } finally {
      setImportingBulkCompanies(false);
    }
  }

  async function handleRunCleanup() {
    setRunningCleanup(true);
    try {
      const res = await authFetch("/api/v1/admin/run-maintenance", {
        method: "POST",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Maintenance cleanup failed");
      pushToast({
        type: "success",
        title: "Maintenance Cleanup Complete",
        description: `Archived ${data.archived} stale postings (>45d/unseen 7d), purged ${data.purged} (>60d), ${data.active_remaining} active remaining.`,
      });
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Maintenance Failed",
        description: err instanceof Error ? err.message : "Could not run cleanup",
      });
    } finally {
      setRunningCleanup(false);
    }
  }

  async function handleToggleActive(row: AdminCompanyRow) {
    setTogglingSlug(row.slug);
    try {
      const res = await authFetch(`/api/v1/admin/companies/${row.slug}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active: !row.active }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Failed to update company status");
      setCompanies((prev) => prev.map((c) => (c.slug === row.slug ? { ...c, active: !row.active } : c)));
      pushToast({
        type: "info",
        title: `${row.name} ${!row.active ? "Activated" : "Paused"}`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Update Failed",
        description: err instanceof Error ? err.message : "Could not toggle status",
      });
    } finally {
      setTogglingSlug(null);
    }
  }

  async function handleQuickAddAndSync(e: FormEvent) {
    e.preventDefault();
    if (!quickCompanyName.trim() || !quickCareersUrl.trim()) return;
    setSavingAndSyncingQuick(true);
    try {
      const res = await authFetch("/api/v1/admin/companies/add-and-sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: quickCompanyName.trim(),
          careers_url: quickCareersUrl.trim(),
          ats_type: quickAtsTypeOverride === "auto" ? null : quickAtsTypeOverride,
          ats_slug: quickAtsSlugOverride.trim() || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Could not add and sync company");

      if (data.sync_error) {
        pushToast({
          type: "error",
          title: `${data.company?.name || quickCompanyName} Saved (Sync Warning)`,
          description: data.sync_error,
        });
      } else {
        pushToast({
          type: "success",
          title: `${data.company?.name || quickCompanyName} Synced (${data.company?.ats_type || "ats"})`,
          description: `+${data.jobs_added ?? 0} added · ${data.jobs_updated ?? 0} updated · ${data.jobs_closed ?? 0} closed.`,
        });
      }
      setQuickCompanyName("");
      setQuickCareersUrl("");
      setQuickAtsTypeOverride("auto");
      setQuickAtsSlugOverride("");
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Add & Sync Failed",
        description: err instanceof Error ? err.message : "Could not save and sync company",
      });
    } finally {
      setSavingAndSyncingQuick(false);
    }
  }

  async function handleAddCompany(e: FormEvent) {
    e.preventDefault();
    setSavingCompany(true);
    try {
      const useAutoDetect =
        newAtsType === "auto" ||
        newAtsType === "workday" ||
        newAtsType === "amazon" ||
        newAtsType === "manual" ||
        newAtsType === "greenhouse" ||
        newAtsType === "lever" ||
        newAtsType === "smartrecruiters" ||
        newAtsType === "ashby";

      if (useAutoDetect && !newDomains.trim()) {
        const res = await authFetch("/api/v1/admin/companies/add-and-sync", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: newName.trim(),
            careers_url: newCareersUrl.trim(),
            ats_type: newAtsType === "auto" ? null : newAtsType,
            ats_slug: newBoardToken.trim() || null,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data?.detail || "Could not add and sync company");
        if (data.sync_error) {
          pushToast({
            type: "error",
            title: `${data.company?.name || newName} Saved (Sync Warning)`,
            description: data.sync_error,
          });
        } else {
          pushToast({
            type: "success",
            title: `${data.company?.name || newName} Saved & Synced`,
            description: `ATS: ${data.company?.ats_type} · +${data.jobs_added ?? 0} added · ${data.jobs_updated ?? 0} updated · ${data.jobs_closed ?? 0} closed.`,
          });
        }
      } else {
        const domainsList = newDomains
          .split(/[,\s;]+/)
          .map((d) => d.trim().toLowerCase().replace(/^@/, ""))
          .filter(Boolean);
        const resolvedAtsType =
          newAtsType === "auto" ? detectAtsPreview(newCareersUrl).atsType : newAtsType;
        const resolvedToken =
          newBoardToken.trim() || detectAtsPreview(newCareersUrl).atsSlug || null;
        const res = await authFetch("/api/v1/admin/companies", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: newName.trim(),
            slug: (newSlug || slugifyName(newName)).trim().toLowerCase(),
            tier: newTier,
            ats_type: resolvedAtsType,
            ats_board_token: resolvedToken,
            careers_url: newCareersUrl.trim(),
            corporate_domains: domainsList,
            active: true,
            brand_color: newBrandColor,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data?.detail || "Could not add company");

        if (["greenhouse", "lever", "smartrecruiters", "ashby", "workday", "amazon"].includes(resolvedAtsType)) {
          const syncRes = await authFetch(
            `/api/v1/admin/companies/${encodeURIComponent(data.id || data.slug)}/sync`,
            { method: "POST" }
          );
          const syncData = await syncRes.json().catch(() => ({}));
          pushToast({
            type: syncRes.ok && !syncData.sync_error ? "success" : "info",
            title: `${data.name} Saved & Synced`,
            description: syncData.sync_error
              ? syncData.sync_error
              : `+${syncData.jobs_added ?? 0} added · ${syncData.jobs_updated ?? 0} updated · ${syncData.jobs_closed ?? 0} closed.`,
          });
        } else {
          pushToast({
            type: "success",
            title: `${data.name} Added to Registry`,
            description: `Configured with ${data.ats_type}. Ready to sync immediately.`,
          });
        }
      }

      setAddModalOpen(false);
      setNewName("");
      setNewSlug("");
      setSlugEdited(false);
      setNewAtsType("auto");
      setNewBoardToken("");
      setNewCareersUrl("");
      setNewDomains("");
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Add Company Failed",
        description: err instanceof Error ? err.message : "Validation failed",
      });
    } finally {
      setSavingCompany(false);
    }
  }

  async function handleReferrerAction(verifId: string, action: "approve" | "reject") {
    setActingReferrerId(verifId);
    try {
      const res = await authFetch(`/api/v1/admin/referrers/${verifId}/${action}`, {
        method: "POST",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || `Failed to ${action} referrer`);
      pushToast({
        type: action === "approve" ? "success" : "info",
        title: action === "approve" ? "Referrer Approved" : "Referrer Rejected",
        description: data.message,
      });
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Action Failed",
        description: err instanceof Error ? err.message : "Could not update referrer",
      });
    } finally {
      setActingReferrerId(null);
    }
  }

  async function handleDeleteInsight(insightId: number) {
    setDeletingInsightId(insightId);
    try {
      const res = await authFetch(`/api/v1/admin/insights/${insightId}`, {
        method: "DELETE",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || "Could not delete insight");
      setInsightsModeration((prev) => prev.filter((ins) => ins.id !== insightId));
      pushToast({
        type: "info",
        title: "Insight Deleted",
        description: `Removed insight #${insightId} from public company pages.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Delete Failed",
        description: err instanceof Error ? err.message : "Could not delete insight",
      });
    } finally {
      setDeletingInsightId(null);
    }
  }

  async function handleApproveProof(proof: AdminProofQueueItem) {
    setActingProofId(proof.id);
    try {
      const res = await authFetch(`/api/v1/admin/proofs/${proof.id}/approve`, {
        method: "POST",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Approval failed");
      pushToast({
        type: "success",
        title: "Escrow Released",
        description: data.message,
      });
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Approval Failed",
        description: err instanceof Error ? err.message : "Could not approve proof",
      });
    } finally {
      setActingProofId(null);
    }
  }

  async function handleRejectProof(e: FormEvent) {
    e.preventDefault();
    if (!rejectingProof) return;
    setActingProofId(rejectingProof.id);
    try {
      const res = await authFetch(`/api/v1/admin/proofs/${rejectingProof.id}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rejection_reason: rejectReason }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Rejection failed");
      pushToast({ type: "info", title: "Proof Rejected", description: data.message });
      setRejectingProof(null);
      setRejectReason("");
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Rejection Failed",
        description: err instanceof Error ? err.message : "Could not reject proof",
      });
    } finally {
      setActingProofId(null);
    }
  }

  async function handleSettleBatch(satDate: string) {
    setSettlingDate(satDate);
    try {
      const res = await authFetch("/api/v1/admin/payouts/settle-batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ payout_batch_saturday: satDate, utr_prefix: "RHUBSAT" }),
      });
      const data: SettleBatchResponse & { detail?: string } = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Settlement failed");
      pushToast({
        type: "success",
        title: "Saturday Batch Settled",
        description: data.message,
      });
      await loadAll();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Settlement Failed",
        description: err instanceof Error ? err.message : "Could not settle batch",
      });
    } finally {
      setSettlingDate(null);
    }
  }

  function exportBatchesCsv() {
    const header = [
      "Saturday Date",
      "Status",
      "Referrers",
      "Entries",
      "Gross INR",
      "Platform Fee INR",
      "Net Payout INR",
    ];
    const rows = batches.map((b) => [
      b.payout_batch_saturday,
      b.batch_status,
      String(b.referrers_count),
      String(b.entries_count),
      String(b.total_gross_inr),
      String(b.total_platform_revenue_inr),
      String(b.total_net_payout_inr),
    ]);
    const csv = [header, ...rows].map((r) => r.join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `referhub_saturday_payouts_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <Badge variant="indigo">
            <ShieldAlert className="h-3.5 w-3.5" />
            Admin-Only Control Center
          </Badge>
          <h1 className="mt-2 font-heading text-2xl font-extrabold tracking-tight text-slate-950">
            ReferHub Admin Operations
          </h1>
          <p className="text-sm text-slate-500">
            Manage multi-tier ATS ingestion, add new companies, approve corporate referrers, and settle Saturday payouts.
          </p>
        </div>

        <button
          type="button"
          onClick={loadAll}
          disabled={loading}
          className="inline-flex items-center gap-1.5 self-start rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 shadow-2xs transition hover:bg-slate-50 disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Data
        </button>
      </div>

      {/* Live Overview KPI Cards */}
      <div className="mt-6 grid grid-cols-2 gap-3.5 lg:grid-cols-6">
        <Card padding="md">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-500">
            <Briefcase className="h-3.5 w-3.5 text-indigo-600" />
            Active India Jobs
          </div>
          <div className="mt-1.5 font-mono text-2xl font-extrabold text-slate-950 tabular-nums">
            {(overview?.active_india_jobs_count ?? 0).toLocaleString()}
          </div>
        </Card>

        <Card padding="md" interactive>
          <button
            type="button"
            onClick={() => setActiveTab("walkins")}
            className="w-full text-left"
          >
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-500">
              <Calendar className="h-3.5 w-3.5 text-amber-600" />
              Walk-in Drives
            </div>
            <div className="mt-1.5 font-mono text-2xl font-extrabold text-amber-600 tabular-nums">
              {(overview?.active_walkins_count ?? walkinDrives.length).toLocaleString()}
            </div>
          </button>
        </Card>

        <Card padding="md">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-500">
            <Building2 className="h-3.5 w-3.5 text-emerald-600" />
            Companies Active
          </div>
          <div className="mt-1.5 font-mono text-2xl font-extrabold text-slate-950 tabular-nums">
            {overview?.active_companies_count ?? 0}
            <span className="text-sm font-medium text-slate-400">
              /{overview?.total_companies ?? 0}
            </span>
          </div>
        </Card>

        <Card padding="md">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-500">
            <ShieldCheck className="h-3.5 w-3.5 text-amber-600" />
            Open Escrow Requests
          </div>
          <div className="mt-1.5 font-mono text-2xl font-extrabold text-slate-950 tabular-nums">
            {overview?.open_escrow_requests ?? 0}
          </div>
        </Card>

        <Card padding="md">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-500">
            <BadgeCheck className="h-3.5 w-3.5 text-indigo-600" />
            Pending Approvals
          </div>
          <div className="mt-1.5 font-mono text-2xl font-extrabold text-amber-600 tabular-nums">
            {(overview?.pending_referrer_verifications ?? 0) +
              (overview?.pending_proofs_count ?? 0)}
          </div>
          <div className="text-[11px] text-slate-400">
            {overview?.pending_referrer_verifications ?? 0} referrers ·{" "}
            {overview?.pending_proofs_count ?? 0} proofs
          </div>
        </Card>

        <Card padding="md" className="col-span-2 lg:col-span-1">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-500">
            <IndianRupee className="h-3.5 w-3.5 text-emerald-600" />
            Saturday Payout Due
          </div>
          <div className="mt-1.5 font-mono text-2xl font-extrabold text-emerald-600 tabular-nums">
            ₹{(overview?.saturday_payout_batch_total_inr ?? 0).toLocaleString()}
          </div>
        </Card>
      </div>

      {/* Main Tabs */}
      <div className="mt-6 flex flex-wrap items-center gap-2 border-b border-slate-200 pb-3">
        <button
          type="button"
          onClick={() => setActiveTab("ingestion")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition sm:text-sm ${
            activeTab === "ingestion"
              ? "bg-indigo-600 text-white shadow-xs"
              : "bg-white text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Building2 className="h-4 w-4" />
          Ingestion &amp; Company Registry ({companiesTotal.toLocaleString()})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("walkins")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition sm:text-sm ${
            activeTab === "walkins"
              ? "bg-amber-600 text-white shadow-xs"
              : "bg-white text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Calendar className="h-4 w-4" />
          Walk-in Interviews ({walkinDrives.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("operations")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition sm:text-sm ${
            activeTab === "operations"
              ? "bg-indigo-600 text-white shadow-xs"
              : "bg-white text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Wallet className="h-4 w-4" />
          Referrer Approvals &amp; Saturday Payouts
        </button>
      </div>

      {loading ? (
        <div className="mt-6">
          <SkeletonCard rows={5} />
        </div>
      ) : activeTab === "ingestion" ? (
        <div className="mt-6 space-y-5">
          {/* Controls Bar */}
          <Card padding="md" className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex flex-wrap items-center gap-3">
              <div
                role="group"
                aria-label="Ingestion scope toggle"
                className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1"
              >
                <button
                  type="button"
                  disabled={updatingScope}
                  onClick={() => handleScopeSwitch("all_india")}
                  className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    scope === "all_india"
                      ? "bg-indigo-600 text-white shadow-2xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  All India Companies
                </button>
                <button
                  type="button"
                  disabled={updatingScope}
                  onClick={() => handleScopeSwitch("top_25")}
                  className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    scope === "top_25"
                      ? "bg-white text-indigo-700 shadow-2xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  Flagship Tier Mode
                </button>
              </div>

              <button
                type="button"
                disabled={syncingAll}
                onClick={() => handleSync()}
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
              >
                {syncingAll ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <RefreshCw className="h-3.5 w-3.5" />
                )}
                Sync All Active Companies
              </button>

              <button
                type="button"
                onClick={() => setBulkModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100"
              >
                <UploadCloud className="h-3.5 w-3.5" />
                Bulk Import Jobs
              </button>

              <button
                type="button"
                onClick={() => setBulkCompaniesModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-semibold text-emerald-700 transition hover:bg-emerald-100"
              >
                <UploadCloud className="h-3.5 w-3.5" />
                Bulk Import Companies (CSV / JSON)
              </button>

              <button
                type="button"
                disabled={runningCleanup}
                onClick={handleRunCleanup}
                className="inline-flex items-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-800 transition hover:bg-amber-100 disabled:opacity-60"
              >
                {runningCleanup ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Trash2 className="h-3.5 w-3.5" />
                )}
                Run 45d Cleanup
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <div className="relative flex-1 sm:w-56 sm:flex-initial">
                <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={companySearch}
                  onChange={(e) => setCompanySearch(e.target.value)}
                  placeholder="Search registry..."
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pr-3 pl-8 text-xs text-slate-800 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>

              <select
                aria-label="Filter companies by active status"
                value={statusFilter}
                onChange={(e) => {
                  setCompanyOffset(0);
                  setStatusFilter(e.target.value as "all" | "active" | "paused");
                }}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 focus:border-indigo-500 focus:outline-none"
              >
                <option value="all">All ({companiesTotal.toLocaleString()})</option>
                <option value="active">Active</option>
                <option value="paused">Paused</option>
              </select>

              <div
                role="group"
                aria-label="Filter by active India roles"
                className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-0.5"
              >
                <button
                  type="button"
                  onClick={() => {
                    setCompanyOffset(0);
                    setHasActiveJobsOnly(false);
                  }}
                  className={`rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition ${
                    !hasActiveJobsOnly
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  All Registered
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setCompanyOffset(0);
                    setHasActiveJobsOnly(true);
                  }}
                  className={`rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition ${
                    hasActiveJobsOnly
                      ? "bg-indigo-600 text-white shadow-2xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  With Active India Roles
                </button>
              </div>

              <button
                type="button"
                onClick={() => setAddModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700"
              >
                <Plus className="h-3.5 w-3.5" />
                Add Company (Auto-Detect ATS)
              </button>

              <button
                type="button"
                onClick={() => setWalkinModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-amber-700"
              >
                <Calendar className="h-3.5 w-3.5" />
                + Post Walk-in Drive
              </button>
            </div>
          </Card>

          {/* Live Background Sync Progress Bar */}
          {syncProgress && syncProgress.status === "running" && (
            <Card padding="md" className="border-indigo-200 bg-indigo-50/70">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-2 font-bold text-indigo-900">
                  <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
                  Background India-Wide Sync Running...
                </div>
                <div className="flex flex-wrap items-center gap-4 font-mono text-indigo-800 tabular-nums">
                  <span>
                    Companies Processed: {syncProgress.companies_processed} / {syncProgress.total_companies}
                  </span>
                  <span>Roles Fetched: {syncProgress.jobs_fetched.toLocaleString()}</span>
                  <span>Elapsed: {syncProgress.elapsed_seconds}s</span>
                </div>
              </div>
              <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-indigo-100">
                <div
                  className="h-full rounded-full bg-indigo-600 transition-all duration-300"
                  style={{
                    width: `${
                      syncProgress.total_companies > 0
                        ? Math.min(
                            100,
                            Math.round(
                              (syncProgress.companies_processed / syncProgress.total_companies) * 100
                            )
                          )
                        : 10
                    }%`,
                  }}
                />
              </div>
            </Card>
          )}

          {/* Add Company (Auto-Detect ATS) Quick Card */}
          <Card padding="md" className="border-emerald-200/80 bg-white">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-bold text-slate-900">
                  Add Company (Auto-Detect ATS)
                </h2>
                <p className="text-xs text-slate-500">
                  Paste a Greenhouse, Lever, SmartRecruiters, Ashby, Workday, or Amazon Jobs URL to pull live India openings at ₹0 cost.
                </p>
              </div>
              {quickCareersUrl.trim() && (
                <Badge variant={detectAtsPreview(quickCareersUrl).atsType === "manual" ? "slate" : "emerald"}>
                  Detected: {detectAtsPreview(quickCareersUrl).atsType}
                  {detectAtsPreview(quickCareersUrl).atsSlug
                    ? ` · ${detectAtsPreview(quickCareersUrl).atsSlug}`
                    : ""}
                </Badge>
              )}
            </div>

            <form
              onSubmit={handleQuickAddAndSync}
              className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-12 md:items-end"
            >
              <div className="md:col-span-3">
                <label className="block text-[11px] font-bold text-slate-700">
                  Company Name
                </label>
                <input
                  type="text"
                  required
                  value={quickCompanyName}
                  onChange={(e) => setQuickCompanyName(e.target.value)}
                  placeholder="e.g. Razorpay"
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>

              <div className="md:col-span-4">
                <label className="block text-[11px] font-bold text-slate-700">
                  Careers / ATS Board URL
                </label>
                <input
                  type="url"
                  required
                  value={quickCareersUrl}
                  onChange={(e) => setQuickCareersUrl(e.target.value)}
                  placeholder="https://boards.greenhouse.io/razorpay"
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>

              <div className="md:col-span-2">
                <label className="block text-[11px] font-bold text-slate-700">
                  ATS Override (Optional)
                </label>
                <select
                  aria-label="ATS Type Override"
                  value={quickAtsTypeOverride}
                  onChange={(e) => setQuickAtsTypeOverride(e.target.value as AtsTypeOption)}
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 text-xs font-medium text-slate-700 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="auto">Auto-Detect</option>
                  <option value="greenhouse">Greenhouse</option>
                  <option value="lever">Lever</option>
                  <option value="smartrecruiters">SmartRecruiters</option>
                  <option value="ashby">Ashby</option>
                  <option value="workday">Workday</option>
                  <option value="amazon">Amazon Jobs</option>
                  <option value="manual">Manual</option>
                </select>
              </div>

              {quickAtsTypeOverride !== "auto" &&
                quickAtsTypeOverride !== "amazon" &&
                quickAtsTypeOverride !== "manual" && (
                  <div className="md:col-span-3">
                    <label className="block text-[11px] font-bold text-slate-700">
                      ATS Slug Override
                    </label>
                    <input
                      type="text"
                      value={quickAtsSlugOverride}
                      onChange={(e) => setQuickAtsSlugOverride(e.target.value)}
                      placeholder="e.g. razorpay or cisco/Cisco_Careers"
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                    />
                  </div>
                )}

              <div className={quickAtsTypeOverride !== "auto" && quickAtsTypeOverride !== "amazon" && quickAtsTypeOverride !== "manual" ? "md:col-span-12 flex justify-end" : "md:col-span-3"}>
                <button
                  type="submit"
                  disabled={savingAndSyncingQuick}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-60 md:w-auto"
                >
                  {savingAndSyncingQuick ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5" />
                  )}
                  Save &amp; Sync Jobs Now
                </button>
              </div>
            </form>
          </Card>

          {/* Synced Companies Table */}
          <Card padding="none" className="overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Synced Companies</h3>
                <p className="text-[11px] text-slate-500">
                  Direct ATS feeds sorted by most recently synced, with active India role counts and 1-click re-sync.
                </p>
              </div>
              <span className="font-mono text-[11px] text-slate-500 tabular-nums">
                {companiesTotal.toLocaleString()} total companies
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-bold tracking-wider text-slate-500 uppercase">
                    <th className="px-4 py-3">Company</th>
                    <th className="px-4 py-3">ATS Type</th>
                    <th className="px-4 py-3">Jobs URL</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Active Roles</th>
                    <th className="px-4 py-3">Last Sync Telemetry</th>
                    <th className="px-4 py-3">Last Synced</th>
                    <th className="px-4 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {companies.map((row) => {
                    const isRowSyncing = syncingSlug === row.slug || syncingAll;
                    return (
                      <tr key={row.slug} className="hover:bg-slate-50/70">
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-2.5">
                            <CompanyLogo
                              companyName={row.name}
                              logoUrl={row.logo_url}
                              brandColor={row.brand_color}
                              size="sm"
                            />
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5 font-bold text-slate-900">
                                {row.name}
                                <Badge variant={row.tier === "top_25" ? "indigo" : "slate"}>
                                  {row.tier === "top_25" ? "flagship" : row.tier}
                                </Badge>
                              </div>
                              <div className="truncate font-mono text-[11px] text-slate-400">
                                {row.corporate_domains.join(", ") || row.slug}
                              </div>
                            </div>
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <span className="inline-flex rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                            {row.ats_type}
                          </span>
                          {row.ats_board_token && (
                            <div className="mt-0.5 max-w-[160px] truncate font-mono text-[10px] text-slate-400">
                              {row.ats_board_token}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-col gap-1">
                            {row.careers_url ? (
                              <a
                                href={row.careers_url}
                                target="_blank"
                                rel="noreferrer"
                                title={row.careers_url}
                                className="inline-flex max-w-[200px] items-center gap-1 font-medium text-indigo-600 hover:text-indigo-800 hover:underline"
                              >
                                <span className="truncate">
                                  {row.careers_url.replace(/^https?:\/\/(www\.)?/, "")}
                                </span>
                                <ExternalLink className="h-3 w-3 shrink-0" />
                              </a>
                            ) : (
                              <span className="text-slate-400">—</span>
                            )}
                            {(() => {
                              const apiUrlStr = getAtsJsonUrl(
                                row.ats_type,
                                row.ats_slug ?? row.ats_board_token,
                                row.careers_url
                              );
                              if (!apiUrlStr) return null;
                              return (
                                <a
                                  href={apiUrlStr}
                                  target="_blank"
                                  rel="noreferrer"
                                  title={apiUrlStr}
                                  className="inline-flex w-fit items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-600 hover:bg-indigo-50 hover:text-indigo-700"
                                >
                                  ATS JSON
                                  <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                                </a>
                              );
                            })()}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            disabled={togglingSlug === row.slug}
                            onClick={() => handleToggleActive(row)}
                            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition ${
                              row.active
                                ? "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                                : "border-slate-200 bg-slate-100 text-slate-500 hover:bg-slate-200"
                            }`}
                          >
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${
                                row.active ? "bg-emerald-600" : "bg-slate-400"
                              }`}
                            />
                            {row.active ? "Active" : "Paused"}
                          </button>
                        </td>
                        <td className="px-4 py-3 font-mono font-bold text-slate-900 tabular-nums">
                          {row.active_job_count.toLocaleString()}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge
                              variant={
                                row.sync_status === "success"
                                  ? "emerald"
                                  : row.sync_status === "error"
                                  ? "rose"
                                  : "amber"
                              }
                            >
                              {row.sync_status}
                            </Badge>
                            <span className="font-mono text-[11px] text-slate-600 tabular-nums">
                              {row.india_matched} India · +{row.new_inserted} new · {row.skipped_unchanged} skip
                            </span>
                          </div>
                          {(row.last_sync_message || row.error_message) && (
                            <div
                              title={row.last_sync_message || row.error_message || ""}
                              className={`mt-0.5 max-w-[260px] truncate text-[10px] ${
                                row.sync_status === "error"
                                  ? "font-medium text-rose-600"
                                  : row.sync_status === "success"
                                  ? "text-emerald-700"
                                  : "text-amber-700"
                              }`}
                            >
                              {row.last_sync_message || row.error_message}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3 font-mono text-[11px] text-slate-500">
                          {row.last_synced_at
                            ? new Date(row.last_synced_at).toLocaleString("en-IN", {
                                day: "2-digit",
                                month: "short",
                                hour: "2-digit",
                                minute: "2-digit",
                              })
                            : "Never"}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            type="button"
                            disabled={isRowSyncing}
                            onClick={() => handleSync(row.slug, row.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-[11px] font-semibold text-indigo-700 transition hover:bg-indigo-100 disabled:opacity-50"
                          >
                            {syncingSlug === row.slug ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <RefreshCw className="h-3 w-3" />
                            )}
                            Sync Now
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50/70 px-4 py-3 text-xs text-slate-600">
              <span className="font-mono tabular-nums">
                Showing {companies.length === 0 ? 0 : companyOffset + 1}–
                {Math.min(companiesTotal, companyOffset + companies.length)} of{" "}
                {companiesTotal.toLocaleString()}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={companyOffset === 0}
                  onClick={() =>
                    setCompanyOffset((prev) => Math.max(0, prev - companyPageLimit))
                  }
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-semibold hover:bg-slate-100 disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Prev
                </button>
                <button
                  type="button"
                  disabled={companyOffset + companyPageLimit >= companiesTotal}
                  onClick={() => setCompanyOffset((prev) => prev + companyPageLimit)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-semibold hover:bg-slate-100 disabled:opacity-40"
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </Card>
        </div>
      ) : activeTab === "walkins" ? (
        <div className="mt-6 space-y-5">
          {/* Verified Walk-in Scout Agent Console (Gemini Google Search Grounded) */}
          <Card padding="md" className="border-indigo-200/80 bg-gradient-to-br from-indigo-50/60 via-white to-emerald-50/40">
            <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="indigo">Gemini Search Grounded</Badge>
                  <h2 className="font-heading text-base font-bold text-slate-950">
                    Walk-in Scout Agent
                  </h2>
                  {agentStatus && (
                    <Badge
                      variant={
                        agentStatus.status === "running"
                          ? "indigo"
                          : agentStatus.status === "completed"
                            ? "emerald"
                            : agentStatus.status === "failed"
                              ? "rose"
                              : "neutral"
                      }
                    >
                      {agentStatus.status.toUpperCase()}
                    </Badge>
                  )}
                </div>
                <p className="mt-1 text-xs text-slate-600">
                  Autonomously discovers Indian walk-in portals via Gemini Search Grounding and adapts across httpx Guest APIs, headless JS rendering, and grounded synthesis with zero-fabrication validation.
                </p>
                {agentStatus && (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                    <Badge variant={agentStatus.gemini_configured ? "emerald" : "rose"}>
                      {agentStatus.gemini_configured
                        ? "Gemini Key Configured"
                        : "Missing GEMINI_API_KEY in backend/.env"}
                    </Badge>
                    <Badge variant={agentStatus.playwright_available ? "emerald" : "amber"}>
                      {agentStatus.playwright_available
                        ? "Playwright Tier 2 Ready"
                        : "Playwright Optional (Tier 1 httpx + Tier 3 Active)"}
                    </Badge>
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Target city scope"
                  value={agentCity}
                  onChange={(e) => setAgentCity(e.target.value)}
                  className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="all_india">All India (9 Grounded Queries)</option>
                  <option value="Hyderabad">Hyderabad</option>
                  <option value="Bengaluru">Bengaluru</option>
                  <option value="Pune">Pune</option>
                  <option value="Chennai">Chennai</option>
                  <option value="Gurugram">Gurugram / NCR</option>
                  <option value="Mumbai">Mumbai</option>
                </select>

                <button
                  type="button"
                  disabled={runningAgent}
                  onClick={async () => {
                    setRunningAgent(true);
                    try {
                      const qs = agentCity !== "all_india" ? `?city=${encodeURIComponent(agentCity)}` : "";
                      const res = await authFetch(`/api/v1/admin/agents/run-walkin-scout${qs}`, {
                        method: "POST",
                      });
                      const data = await res.json().catch(() => ({}));
                      if (!res.ok) throw new Error(data?.detail || "Failed to launch Walk-in Scout Agent");
                      setAgentStatus(data);
                      pushToast({
                        type: "info",
                        title: "Walk-in Scout Agent Started",
                        description: "Running Gemini Google Search Grounded discovery in the background...",
                      });
                    } catch (err) {
                      setRunningAgent(false);
                      pushToast({
                        type: "error",
                        title: "Agent Launch Failed",
                        description: err instanceof Error ? err.message : "Could not start agent",
                      });
                    }
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-slate-800 disabled:opacity-60"
                >
                  {runningAgent ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
                  )}
                  Run Walk-in Scout Agent
                </button>
              </div>
            </div>

            {agentStatus &&
              (agentStatus.status !== "idle" ||
                agentStatus.logs.length > 0 ||
                (agentStatus.discovered_websites?.length ?? 0) > 0) && (
              <div className="mt-3 space-y-2.5 border-t border-slate-200/70 pt-3">
                <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700 tabular-nums">
                  <span>
                    Grounded Queries:{" "}
                    <strong>
                      {agentStatus.queries_run}/{agentStatus.queries_total}
                    </strong>
                  </span>
                  <span>
                    Pages Paginated:{" "}
                    <strong>{agentStatus.pages_paginated ?? 0}</strong>
                  </span>
                  <span>
                    Full Descriptions Read:{" "}
                    <strong>{agentStatus.full_descriptions_read ?? 0}</strong>
                  </span>
                  <span className="text-indigo-700">
                    Multi-Role Expanded:{" "}
                    <strong>{agentStatus.multi_role_drives_expanded ?? 0}</strong>
                  </span>
                  <span className="text-emerald-700">
                    Auto-Published: <strong>{agentStatus.auto_published_count}</strong>
                  </span>
                  <span className="text-amber-700">
                    Pending Review: <strong>{agentStatus.pending_review_count}</strong>
                  </span>
                  <span className="text-rose-700">
                    Rejected Expired/Invalid:{" "}
                    <strong>
                      {agentStatus.rejected_expired_count}/{agentStatus.rejected_invalid_count}
                    </strong>
                  </span>
                  <span>Elapsed: {agentStatus.elapsed_seconds}s</span>
                </div>

                {(agentStatus.discovered_websites?.length ?? 0) > 0 && (
                  <div className="rounded-xl border border-slate-200/80 bg-white/80 p-2.5">
                    <div className="mb-1.5 text-[10px] font-bold tracking-wider text-slate-500 uppercase">
                      Discovered Websites &amp; Portals ({agentStatus.discovered_websites?.length ?? 0})
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {agentStatus.discovered_websites?.map((site) => (
                        <a
                          key={site.domain}
                          href={site.sample_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-700 transition hover:border-indigo-300 hover:bg-indigo-50"
                        >
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${
                              site.status === "blocked"
                                ? "bg-amber-500"
                                : site.status === "error"
                                  ? "bg-rose-500"
                                  : "bg-emerald-500"
                            }`}
                          />
                          <span className="font-semibold text-slate-900">{site.domain}</span>
                          <span className="font-mono text-[10px] text-slate-500 tabular-nums">
                            {site.drives_found} {site.drives_found === 1 ? "drive" : "drives"}
                          </span>
                        </a>
                      ))}
                    </div>
                  </div>
                )}

                {agentStatus.last_error && (
                  <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800">
                    {agentStatus.last_error}
                  </div>
                )}

                {agentStatus.logs.length > 0 && (
                  <div className="max-h-36 overflow-y-auto rounded-xl border border-slate-200 bg-slate-950 p-3 font-mono text-[11px] leading-relaxed text-slate-200">
                    {agentStatus.logs.map((line, i) => (
                      <div key={i}>{line}</div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </Card>

          {/* Walk-in Toolbar */}
          <Card padding="md" className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="font-heading text-lg font-bold text-slate-950">
                Walk-in Interviews &amp; LinkedIn Drive Extractor
              </h2>
              <p className="text-xs text-slate-500">
                Discover upcoming India hiring drives automatically or paste any LinkedIn recruiter post to extract and publish in one click.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={syncingWalkins}
                onClick={async () => {
                  setSyncingWalkins(true);
                  try {
                    const res = await authFetch("/api/v1/admin/sync-walkins?background=true", {
                      method: "POST",
                    });
                    const data = await res.json().catch(() => ({}));
                    if (!res.ok) throw new Error(data?.detail || "Walk-in sync failed");
                    setWalkinSyncProgress(data);
                    pushToast({
                      type: "info",
                      title: "12-City Walk-in Crawler Started",
                      description: "Crawling multi-city walk-ins and LinkedIn recruiter posts in the background...",
                    });
                  } catch (err) {
                    setSyncingWalkins(false);
                    pushToast({
                      type: "error",
                      title: "Walk-in Sync Failed",
                      description: err instanceof Error ? err.message : "Could not sync walk-ins",
                    });
                  }
                }}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
              >
                {syncingWalkins ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <RefreshCw className="h-3.5 w-3.5" />
                )}
                Sync Walk-in Interviews
              </button>

              <button
                type="button"
                onClick={() => {
                  setParsedPreview(null);
                  setParsedValidationErrors([]);
                  setLinkedinModalOpen(true);
                }}
                className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100"
              >
                <Sparkles className="h-3.5 w-3.5" />
                Paste Single LinkedIn Post
              </button>

              <button
                type="button"
                onClick={() => {
                  setWalkinBulkResult(null);
                  setWalkinBulkModalOpen(true);
                }}
                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-semibold text-emerald-700 transition hover:bg-emerald-100"
              >
                <UploadCloud className="h-3.5 w-3.5" />
                Bulk Paste Walk-in Posts (10–50 Posts)
              </button>

              <button
                type="button"
                onClick={() => setWalkinModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-amber-700"
              >
                <Plus className="h-3.5 w-3.5" />
                Post Walk-in Drive
              </button>
            </div>
          </Card>

          {walkinSyncProgress &&
            !walkinSyncProgress.serper_configured &&
            !walkinSyncProgress.jsearch_configured && (
              <div className="flex flex-wrap items-start justify-between gap-2 rounded-2xl border border-amber-200 bg-amber-50/80 px-4 py-3 text-xs text-amber-950">
                <div className="flex items-start gap-2">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <div>
                    <span className="font-bold">Zero-Key Discovery Mode Active:</span>{" "}
                    <code className="rounded bg-amber-100 px-1 py-0.5 font-mono text-[11px]">
                      SERPER_API_KEY
                    </code>{" "}
                    and{" "}
                    <code className="rounded bg-amber-100 px-1 py-0.5 font-mono text-[11px]">
                      JSEARCH_API_KEY
                    </code>{" "}
                    are empty in <code className="font-mono text-[11px]">backend/.env</code>.
                    Adding a free <code className="font-mono text-[11px]">SERPER_API_KEY</code> unlocks{" "}
                    <strong>500+ Google &amp; LinkedIn walk-in results per sync</strong> (plus you can paste 10–50 posts anytime via Bulk Paste).
                  </div>
                </div>
              </div>
            )}

          {walkinSyncProgress && (
            <Card padding="sm" className="border-indigo-200 bg-indigo-50/60 text-xs text-indigo-950">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-semibold">
                  {walkinSyncProgress.status === "running" && (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-600" />
                  )}
                  <span>
                    Walk-in Crawler:{" "}
                    <span className="uppercase">{walkinSyncProgress.phase || walkinSyncProgress.status}</span>
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] tabular-nums">
                  <span>
                    Fetched:{" "}
                    <strong>
                      {walkinSyncProgress.raw_candidates_fetched ?? walkinSyncProgress.raw_fetched ?? walkinSyncProgress.fetched ?? 0}
                    </strong>
                  </span>
                  <span className="text-emerald-800">
                    Active Walk-ins in DB:{" "}
                    <strong>
                      {walkinSyncProgress.total_active_walkins ??
                        overview?.active_walkins_count ??
                        walkinDrives.filter((d) => d.is_active).length}
                    </strong>
                  </span>
                  <span>
                    New/Updated:{" "}
                    <strong>
                      {walkinSyncProgress.new_inserted ?? 0}/{walkinSyncProgress.updated ?? 0}
                    </strong>
                  </span>
                  <span className="text-rose-700">
                    Skipped Remote/No-City/Expired:{" "}
                    <strong>
                      {walkinSyncProgress.rejected_remote ?? 0}/
                      {walkinSyncProgress.rejected_no_city ?? 0}/
                      {walkinSyncProgress.rejected_expired ?? 0}
                    </strong>
                  </span>
                  <span>Elapsed: {walkinSyncProgress.elapsed_seconds ?? 0}s</span>
                </div>
              </div>
            </Card>
          )}

          {/* Moderation Queue Filter Bar */}
          {(() => {
            const pendingList = walkinDrives.filter(
              (d) => d.review_status === "pending_review" || !d.is_active
            );
            const approvedList = walkinDrives.filter(
              (d) => d.review_status !== "pending_review" && d.is_active
            );
            const visibleWalkins =
              walkinReviewFilter === "pending_review"
                ? pendingList
                : walkinReviewFilter === "approved"
                  ? approvedList
                  : walkinDrives;

            return (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-2xs">
                    <button
                      type="button"
                      onClick={() => setWalkinReviewFilter("all")}
                      className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                        walkinReviewFilter === "all"
                          ? "bg-slate-900 text-white"
                          : "text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      All Drives ({walkinDrives.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setWalkinReviewFilter("pending_review")}
                      className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                        walkinReviewFilter === "pending_review"
                          ? "bg-amber-600 text-white"
                          : "text-amber-800 hover:bg-amber-50"
                      }`}
                    >
                      Pending Review ({pendingList.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setWalkinReviewFilter("approved")}
                      className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                        walkinReviewFilter === "approved"
                          ? "bg-emerald-600 text-white"
                          : "text-emerald-800 hover:bg-emerald-50"
                      }`}
                    >
                      Live Published ({approvedList.length})
                    </button>
                  </div>
                </div>

                {visibleWalkins.length === 0 ? (
                  <EmptyState
                    title={
                      walkinReviewFilter === "pending_review"
                        ? "No walk-in drives awaiting review"
                        : "No active upcoming walk-in drives yet"
                    }
                    description="Run the Walk-in Scout Agent, paste a LinkedIn recruiter post, or publish a drive manually."
                  />
                ) : (
                  <Card padding="none" className="overflow-hidden">
                    <div className="overflow-x-auto">
                      <table className="w-full border-collapse text-left text-xs">
                        <thead>
                          <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-bold tracking-wider text-slate-500 uppercase">
                            <th className="px-4 py-3">Company &amp; Role</th>
                            <th className="px-4 py-3">Drive Date &amp; Slot</th>
                            <th className="px-4 py-3">City &amp; Venue</th>
                            <th className="px-4 py-3">POC / Source</th>
                            <th className="px-4 py-3 text-right">Actions</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 bg-white">
                          {visibleWalkins.map((drive) => {
                            const isPending =
                              drive.review_status === "pending_review" || !drive.is_active;
                            return (
                              <tr key={drive.id} className="hover:bg-slate-50/70">
                                <td className="px-4 py-3">
                                  <div className="flex items-center gap-2.5">
                                    <CompanyLogo companyName={drive.company_name} size="sm" />
                                    <div>
                                      <div className="flex flex-wrap items-center gap-1.5 font-bold text-slate-900">
                                        <span>{drive.title}</span>
                                        {isPending && (
                                          <Badge variant="amber">Pending Review</Badge>
                                        )}
                                      </div>
                                      <div className="text-[11px] text-slate-500">
                                        {drive.company_name}
                                        {drive.walkin_category ? ` • ${drive.walkin_category}` : ""}
                                        {drive.experience_label ? ` • ${drive.experience_label}` : ""}
                                      </div>
                                    </div>
                                  </div>
                                </td>
                                <td className="px-4 py-3 font-mono">
                                  <div className="font-bold text-amber-700">
                                    {drive.walkin_date || "TBD"}
                                  </div>
                                  <div className="text-[11px] text-slate-500">
                                    {drive.walkin_time_slot || "—"}
                                  </div>
                                </td>
                                <td className="px-4 py-3">
                                  <Badge variant="emerald">{drive.walkin_city || "India"}</Badge>
                                  <div className="mt-1 max-w-[260px] truncate text-[11px] text-slate-500" title={drive.walkin_venue || ""}>
                                    {drive.walkin_venue || "—"}
                                  </div>
                                </td>
                                <td className="px-4 py-3">
                                  {drive.walkin_poc_details && (
                                    <div className="max-w-[180px] truncate font-mono text-[11px] text-slate-700">
                                      {drive.walkin_poc_details}
                                    </div>
                                  )}
                                  {(drive.source_post_url || drive.apply_url) && (
                                    <a
                                      href={drive.source_post_url || drive.apply_url}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="mt-0.5 inline-flex items-center gap-1 font-semibold text-indigo-600 hover:underline"
                                    >
                                      {drive.source_post_url ? "LinkedIn / Source" : "Apply URL"}
                                      <ExternalLink className="h-3 w-3" />
                                    </a>
                                  )}
                                </td>
                                <td className="px-4 py-3 text-right">
                                  <div className="inline-flex items-center gap-1.5">
                                    {isPending && (
                                      <button
                                        type="button"
                                        disabled={approvingWalkinId === drive.id}
                                        onClick={async () => {
                                          setApprovingWalkinId(drive.id);
                                          try {
                                            const res = await authFetch(
                                              `/api/v1/admin/walkins/${drive.id}/approve`,
                                              { method: "POST" }
                                            );
                                            if (!res.ok) throw new Error("Approval failed");
                                            pushToast({
                                              type: "success",
                                              title: "Walk-in Drive Approved",
                                              description: `${drive.company_name} — ${drive.title} is now live on /walk-ins.`,
                                            });
                                            await loadAll();
                                          } catch (err) {
                                            pushToast({
                                              type: "error",
                                              title: "Approval Failed",
                                              description: err instanceof Error ? err.message : "Could not approve",
                                            });
                                          } finally {
                                            setApprovingWalkinId(null);
                                          }
                                        }}
                                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-50"
                                      >
                                        {approvingWalkinId === drive.id ? (
                                          <Loader2 className="h-3 w-3 animate-spin" />
                                        ) : (
                                          <CheckCircle2 className="h-3 w-3" />
                                        )}
                                        Approve
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setEditingWalkinDrive(drive);
                                        setEditWalkinTitle(drive.title);
                                        setEditWalkinDate(drive.walkin_date || "");
                                        setEditWalkinTimeSlot(drive.walkin_time_slot || "");
                                        setEditWalkinCity(drive.walkin_city || "");
                                        setEditWalkinVenue(drive.walkin_venue || "");
                                        setEditWalkinPoc(drive.walkin_poc_details || "");
                                        setEditWalkinExpMin(String(drive.experience_min_years ?? 0));
                                        setEditWalkinExpMax(
                                          drive.experience_max_years != null
                                            ? String(drive.experience_max_years)
                                            : ""
                                        );
                                        setEditWalkinSourceUrl(drive.source_post_url || "");
                                      }}
                                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                                    >
                                      <Pencil className="h-3 w-3" />
                                      Edit
                                    </button>
                                    <button
                                      type="button"
                                      disabled={deletingWalkinId === drive.id}
                                      onClick={async () => {
                                        setDeletingWalkinId(drive.id);
                                        try {
                                          const res = await authFetch(
                                            `/api/v1/admin/walkins/${drive.id}`,
                                            { method: "DELETE" }
                                          );
                                          if (!res.ok) throw new Error("Failed to delete drive");
                                          pushToast({
                                            type: "info",
                                            title: "Walk-in Drive Deleted",
                                            description: `${drive.company_name} — ${drive.title} removed.`,
                                          });
                                          await loadAll();
                                        } catch (err) {
                                          pushToast({
                                            type: "error",
                                            title: "Delete Failed",
                                            description:
                                              err instanceof Error ? err.message : "Could not delete",
                                          });
                                        } finally {
                                          setDeletingWalkinId(null);
                                        }
                                      }}
                                      className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                                    >
                                      {deletingWalkinId === drive.id ? (
                                        <Loader2 className="h-3 w-3 animate-spin" />
                                      ) : (
                                        <Trash2 className="h-3 w-3" />
                                      )}
                                      Delete
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </Card>
                )}
              </>
            );
          })()}
        </div>
      ) : (
        <div className="mt-6 space-y-8">
          {/* Top Requested Companies (0 Referrers Yet) Leaderboard */}
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-heading text-lg font-bold text-slate-900">
                  Top Requested Companies (0 Referrers Yet)
                </h2>
                <p className="text-xs text-slate-500">
                  Recruit verified employees here first based on live candidate waitlist demand.
                </p>
              </div>
              <Badge variant="amber" className="font-mono tabular-nums">
                {companyDemand.length} companies in demand
              </Badge>
            </div>
            {companyDemand.length === 0 ? (
              <Card padding="md" className="text-xs text-slate-500">
                No zero-referrer companies have candidate waitlist requests yet.
              </Card>
            ) : (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {companyDemand.map((item, idx) => (
                  <Card key={item.company_id} padding="md" className="flex items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-3">
                      <span className="font-mono text-xs font-bold text-slate-400">
                        #{idx + 1}
                      </span>
                      <CompanyLogo companyName={item.company_name} logoUrl={item.logo_url} size="sm" />
                      <div className="min-w-0">
                        <div className="truncate text-sm font-bold text-slate-900">
                          {item.company_name}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {item.active_jobs_count.toLocaleString()} active jobs
                        </div>
                      </div>
                    </div>
                    <Badge variant="amber" className="shrink-0 font-mono text-xs font-bold tabular-nums">
                      {item.demand_count} waiting
                    </Badge>
                  </Card>
                ))}
              </div>
            )}
          </div>

          {/* Referrer Verification Approvals */}
          <div className="space-y-3">
            <h2 className="font-heading text-lg font-bold text-slate-900">
              Corporate Referrer Verifications ({referrers.length})
            </h2>
            {referrers.length === 0 ? (
              <EmptyState
                title="No corporate referrer submissions yet"
                description="OTP-verified employees awaiting approval or approved referrers appear here."
              />
            ) : (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {referrers.map((r) => (
                  <Card key={r.id} padding="md" className="flex flex-col justify-between gap-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex items-center gap-3">
                        <CompanyLogo companyName={r.company_name} size="md" />
                        <div>
                          <div className="text-sm font-bold text-slate-950">
                            {r.full_name}
                          </div>
                          <div className="font-mono text-xs text-slate-600">
                            {r.work_email}
                          </div>
                          <div className="text-[11px] text-slate-500">
                            {r.company_name}
                            {r.department_or_title ? ` · ${r.department_or_title}` : ""}
                            {r.employee_tenure_years !== null
                              ? ` · ${r.employee_tenure_years}y tenure`
                              : ""}
                          </div>
                        </div>
                      </div>

                      <Badge
                        variant={
                          r.verification_status === "approved"
                            ? "emerald"
                            : r.verification_status === "rejected"
                            ? "rose"
                            : "amber"
                        }
                      >
                        {r.verification_status}
                      </Badge>
                    </div>

                    <div className="flex items-center justify-between border-t border-slate-100 pt-2.5">
                      <span className="text-[11px] text-slate-500">
                        OTP Verified: {r.work_email_verified ? "Yes" : "No"}
                        {r.upi_id ? ` · UPI: ${r.upi_id}` : ""}
                      </span>
                      <div className="flex items-center gap-2">
                        {r.verification_status !== "approved" && (
                          <button
                            type="button"
                            disabled={actingReferrerId === r.id || !r.work_email_verified}
                            onClick={() => handleReferrerAction(r.id, "approve")}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                          >
                            <CheckCircle2 className="h-3 w-3" />
                            Approve
                          </button>
                        )}
                        {r.verification_status !== "rejected" && (
                          <button
                            type="button"
                            disabled={actingReferrerId === r.id}
                            onClick={() => handleReferrerAction(r.id, "reject")}
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                          >
                            <XCircle className="h-3 w-3" />
                            Reject
                          </button>
                        )}
                      </div>
                    </div>
                  </Card>
                ))}
              </div>
            )}
          </div>

          {/* Proof Review Queue */}
          <div className="space-y-3">
            <h2 className="font-heading text-lg font-bold text-slate-900">
              Referral Proof Queue ({proofs.length})
            </h2>
            {proofs.length === 0 ? (
              <EmptyState
                title="No referral proofs submitted yet"
                description="Referrer confirmation screenshots awaiting escrow release appear here."
              />
            ) : (
              <div className="space-y-3">
                {proofs.map((proof) => {
                  const isPending = proof.review_status === "pending_admin_review";
                  const mediaUrl = apiUrl(proof.proof_url);
                  return (
                    <Card key={proof.id} padding="md">
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                        <div className="flex items-center gap-3">
                          <CompanyLogo companyName={proof.company_name} size="md" />
                          <div>
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-bold text-slate-950">
                                {proof.company_name} — {proof.job_title}
                              </span>
                              <Badge
                                variant={
                                  proof.review_status === "approved"
                                    ? "emerald"
                                    : proof.review_status === "pending_admin_review"
                                    ? "amber"
                                    : "rose"
                                }
                              >
                                {proof.review_status}
                              </Badge>
                            </div>
                            <p className="text-xs text-slate-600">
                              Candidate: {proof.candidate_name} · Referrer: {proof.referrer_name} ({proof.referrer_work_email})
                            </p>
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-2">
                          <a
                            href={mediaUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                          >
                            View Proof
                            <ExternalLink className="h-3 w-3" />
                          </a>
                          {isPending && (
                            <>
                              <button
                                type="button"
                                disabled={actingProofId === proof.id}
                                onClick={() => handleApproveProof(proof)}
                                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                              >
                                <CheckCircle2 className="h-3.5 w-3.5" />
                                Approve Escrow
                              </button>
                              <button
                                type="button"
                                disabled={actingProofId === proof.id}
                                onClick={() => {
                                  setRejectingProof(proof);
                                  setRejectReason("Screenshot does not show requisition ID.");
                                }}
                                className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                              >
                                Reject
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                    </Card>
                  );
                })}
              </div>
            )}
          </div>

          {/* Weekly Saturday Payout Batches */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="font-heading text-lg font-bold text-slate-900">
                Weekly Saturday UPI Payout Batches
              </h2>
              {batches.length > 0 && (
                <button
                  type="button"
                  onClick={exportBatchesCsv}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  Export Payout CSV
                </button>
              )}
            </div>

            {batches.length === 0 ? (
              <EmptyState
                title="No payout batches scheduled yet"
                description="Approving submitted referral proofs automatically schedules Saturday UPI payouts."
              />
            ) : (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {batches.map((b) => (
                  <Card key={b.payout_batch_saturday} padding="lg">
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="font-mono text-sm font-extrabold text-slate-950">
                          Saturday {b.payout_batch_saturday}
                        </div>
                        <div className="text-xs text-slate-500">
                          {b.referrers_count} referrers · {b.entries_count} referrals
                        </div>
                      </div>
                      <Badge
                        variant={
                          b.batch_status === "settled"
                            ? "emerald"
                            : b.batch_status === "partially_settled"
                            ? "indigo"
                            : "amber"
                        }
                      >
                        {b.batch_status}
                      </Badge>
                    </div>

                    <div className="mt-4 grid grid-cols-3 gap-2 rounded-xl bg-slate-50 p-3 text-xs">
                      <div>
                        <span className="text-slate-400">Gross</span>
                        <div className="font-mono font-bold text-slate-800">
                          ₹{b.total_gross_inr}
                        </div>
                      </div>
                      <div>
                        <span className="text-slate-400">Platform</span>
                        <div className="font-mono font-bold text-indigo-700">
                          ₹{b.total_platform_revenue_inr}
                        </div>
                      </div>
                      <div>
                        <span className="text-slate-400">Net Payout</span>
                        <div className="font-mono font-bold text-emerald-700">
                          ₹{b.total_net_payout_inr}
                        </div>
                      </div>
                    </div>

                    {b.scheduled_count > 0 && (
                      <button
                        type="button"
                        disabled={settlingDate === b.payout_batch_saturday}
                        onClick={() => handleSettleBatch(b.payout_batch_saturday)}
                        className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                      >
                        {settlingDate === b.payout_batch_saturday ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <CheckCircle2 className="h-3.5 w-3.5" />
                        )}
                        Settle Saturday UPI Batch ({b.scheduled_count} pending)
                      </button>
                    )}
                  </Card>
                ))}
              </div>
            )}
          </div>

          {/* Anonymous Company Insights Moderation */}
          <div className="space-y-3 border-t border-slate-200 pt-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-heading text-lg font-bold text-slate-900">
                  Company Interview &amp; CTC Insights Moderation
                </h2>
                <p className="text-xs text-slate-500">
                  Remove spam or low-quality anonymous insights (`DELETE /api/v1/admin/insights/{"{id}"}`).
                </p>
              </div>
              <Badge variant="slate" className="font-mono tabular-nums">
                {insightsModeration.length} entries
              </Badge>
            </div>

            {insightsModeration.length === 0 ? (
              <Card padding="md" className="text-xs text-slate-500">
                No anonymous interview or CTC insights submitted yet.
              </Card>
            ) : (
              <div className="space-y-2.5">
                {insightsModeration.map((ins) => (
                  <Card key={ins.id} padding="md" className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="indigo">{ins.company_name}</Badge>
                        <Badge variant="emerald">{ins.contributor_badge}</Badge>
                        <Badge variant="amber" className="font-mono tabular-nums">
                          {ins.experience_years}+ yrs
                        </Badge>
                        <span className="text-[11px] text-slate-400">
                          {ins.created_at} • {ins.helpful_count} helpful
                        </span>
                      </div>
                      <div className="text-sm font-bold text-slate-900">
                        {ins.role_title} ({ins.location}) — {ins.interview_outcome} • {ins.difficulty}
                      </div>
                      {ins.total_ctc_lpa !== null && (
                        <div className="font-mono text-xs text-emerald-700 tabular-nums">
                          Base: {ins.base_ctc_lpa !== null ? `₹${ins.base_ctc_lpa} LPA` : "—"} • Total: ₹{ins.total_ctc_lpa} LPA
                        </div>
                      )}
                      {ins.interview_tips && (
                        <p className="line-clamp-2 text-xs text-slate-600">
                          {ins.interview_tips}
                        </p>
                      )}
                    </div>
                    <button
                      type="button"
                      disabled={deletingInsightId === ins.id}
                      onClick={() => handleDeleteInsight(ins.id)}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                    >
                      {deletingInsightId === ins.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Trash2 className="h-3.5 w-3.5" />
                      )}
                      Delete
                    </button>
                  </Card>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* + Add Company (Auto-Detect ATS) Modal */}
      <Modal
        open={addModalOpen}
        onClose={() => !savingCompany && setAddModalOpen(false)}
        title="Add Company (Auto-Detect ATS)"
        subtitle="Paste a company's career board URL to auto-detect its free public ATS feed and sync India roles immediately."
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleAddCompany} className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-bold text-slate-700">
                Company Name
              </label>
              <input
                type="text"
                required
                value={newName}
                onChange={(e) => {
                  const val = e.target.value;
                  setNewName(val);
                  if (!slugEdited) setNewSlug(slugifyName(val));
                }}
                placeholder="e.g. Stripe"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-bold text-slate-700">
                Slug
              </label>
              <input
                type="text"
                required
                value={newSlug}
                onChange={(e) => {
                  setSlugEdited(true);
                  setNewSlug(slugifyName(e.target.value));
                }}
                placeholder="stripe"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-2">
              <label className="block text-xs font-bold text-slate-700">
                Careers / ATS Board URL
              </label>
              {newCareersUrl.trim() && (
                <span className="font-mono text-[10px] font-semibold text-emerald-700">
                  Detected: {detectAtsPreview(newCareersUrl).atsType}
                  {detectAtsPreview(newCareersUrl).atsSlug
                    ? ` (${detectAtsPreview(newCareersUrl).atsSlug})`
                    : ""}
                </span>
              )}
            </div>
            <input
              type="url"
              required
              value={newCareersUrl}
              onChange={(e) => setNewCareersUrl(e.target.value)}
              placeholder="https://boards.greenhouse.io/razorpay"
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-bold text-slate-700">
                ATS Type (Optional Override)
              </label>
              <select
                value={newAtsType}
                onChange={(e) => setNewAtsType(e.target.value as AtsTypeOption)}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              >
                {(Object.keys(ATS_TYPE_LABELS) as AtsTypeOption[]).map((key) => (
                  <option key={key} value={key}>
                    {ATS_TYPE_LABELS[key]}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-bold text-slate-700">
                Tier Scope
              </label>
              <select
                value={newTier}
                onChange={(e) => setNewTier(e.target.value as "top_25" | "all_india")}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              >
                <option value="all_india">all_india</option>
                <option value="top_25">flagship</option>
              </select>
            </div>
          </div>

          {newAtsType !== "ai_scout" && newAtsType !== "amazon" && newAtsType !== "manual" && (
            <div>
              <label className="block text-xs font-bold text-slate-700">
                ATS Board Token / Slug {newAtsType === "auto" ? "(Optional override)" : ""}
              </label>
              <input
                type="text"
                required={newAtsType !== "auto"}
                value={newBoardToken}
                onChange={(e) => setNewBoardToken(e.target.value)}
                placeholder="Auto-detected from URL, or enter e.g. razorpay / cisco/Cisco_Careers"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="sm:col-span-2">
              <label className="block text-xs font-bold text-slate-700">
                Corporate Work Email Domain(s) (Optional)
              </label>
              <input
                type="text"
                value={newDomains}
                onChange={(e) => setNewDomains(e.target.value)}
                placeholder="e.g. stripe.com"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700">
                Brand Color
              </label>
              <input
                type="color"
                value={newBrandColor}
                onChange={(e) => setNewBrandColor(e.target.value)}
                className="mt-1 h-10 w-full cursor-pointer rounded-xl border border-slate-200 bg-white p-1"
              />
            </div>
          </div>

          <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={savingCompany}
              onClick={() => setAddModalOpen(false)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={savingCompany}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              {savingCompany ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Save &amp; Sync Jobs Now
            </button>
          </div>
        </form>
      </Modal>

      {/* Reject Proof Modal */}
      <Modal
        open={Boolean(rejectingProof)}
        onClose={() => setRejectingProof(null)}
        title="Reject Proof & Request Resubmission"
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleRejectProof} className="space-y-4">
          <div>
            <label className="block text-xs font-bold text-slate-700">
              Rejection Reason
            </label>
            <textarea
              required
              rows={3}
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm focus:border-rose-500 focus:bg-white focus:outline-none"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setRejectingProof(null)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700"
            >
              Confirm Reject
            </button>
          </div>
        </form>
      </Modal>

      {/* Bulk Job Feed Import Modal */}
      <Modal
        open={bulkModalOpen}
        onClose={() => !importingBulk && setBulkModalOpen(false)}
        title="Bulk Import India Job Feed (CSV / JSON)"
        subtitle="Automatically discovers companies, runs experience_parser, filters to India, and batches 1,000-row PostgreSQL upserts."
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleBulkImportSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-bold text-slate-700">
              Select CSV or JSON Feed File
            </label>
            <input
              type="file"
              accept=".csv,.json"
              required
              onChange={(e) => setBulkFile(e.target.files?.[0] ?? null)}
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-xs text-slate-700"
            />
            <p className="mt-1.5 text-[11px] text-slate-500">
              Required fields: <span className="font-mono">company_name, title, external_job_id, apply_url</span> (plus optional <span className="font-mono">location, description, skills, posted_at</span>).
            </p>
          </div>
          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={importingBulk}
              onClick={() => setBulkModalOpen(false)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!bulkFile || importingBulk}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {importingBulk ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <UploadCloud className="h-3.5 w-3.5" />
              )}
              Import Feed
            </button>
          </div>
        </form>
      </Modal>

      {/* Bulk Company Registry Import Modal */}
      <Modal
        open={bulkCompaniesModalOpen}
        onClose={() => !importingBulkCompanies && setBulkCompaniesModalOpen(false)}
        title="Bulk Import Companies (CSV / JSON)"
        subtitle="Import hundreds or thousands of companies into ReferHub's registry + PostgreSQL and optionally kick off sync."
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleBulkCompaniesSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-bold text-slate-700">
              Upload CSV or JSON File
            </label>
            <input
              type="file"
              accept=".csv,.json"
              onChange={(e) => setBulkCompaniesFile(e.target.files?.[0] ?? null)}
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-xs text-slate-700"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700">
              Or Paste CSV / JSON Text
            </label>
            <textarea
              rows={5}
              value={bulkCompaniesText}
              onChange={(e) => setBulkCompaniesText(e.target.value)}
              placeholder={"name,ats_type,ats_board_token,careers_url,corporate_domains\nZeta,greenhouse,zeta,https://careers.zeta.tech,zeta.tech"}
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 p-3 font-mono text-xs text-slate-800 focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
            <p className="mt-1 text-[11px] text-slate-500">
              Required: <span className="font-mono">name</span>. Optional:{" "}
              <span className="font-mono">
                slug, ats_type, ats_board_token, careers_url, corporate_domains
              </span>
              .
            </p>
          </div>

          <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
            <input
              type="checkbox"
              checked={bulkCompaniesTriggerSync}
              onChange={(e) => setBulkCompaniesTriggerSync(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
            Immediately trigger background job sync after importing
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={importingBulkCompanies}
              onClick={() => setBulkCompaniesModalOpen(false)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={(!bulkCompaniesFile && !bulkCompaniesText.trim()) || importingBulkCompanies}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              {importingBulkCompanies ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <UploadCloud className="h-3.5 w-3.5" />
              )}
              Import Companies
            </button>
          </div>
        </form>
      </Modal>

      {/* Post Walk-in Drive Modal */}
      <Modal
        open={walkinModalOpen}
        onClose={() => !savingWalkin && setWalkinModalOpen(false)}
        title="Publish Verified Walk-in Interview Drive"
        subtitle="Publishes directly to the Walk-in Interviews feed and auto-expires after the drive date."
        maxWidthClass="max-w-lg"
      >
        <form
          onSubmit={async (e: FormEvent) => {
            e.preventDefault();
            setSavingWalkin(true);
            try {
              const docsList = walkinDocs
                .split("\n")
                .map((d) => d.trim())
                .filter(Boolean);
              const res = await authFetch("/api/v1/admin/walkin-drives", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  company_name: walkinCompanyName.trim(),
                  title: walkinTitle.trim(),
                  experience_range: walkinExpRange.trim() || null,
                  walkin_date: walkinDate,
                  walkin_time_slot: walkinTimeSlot.trim(),
                  walkin_city: walkinCity.trim(),
                  walkin_venue: walkinVenue.trim(),
                  walkin_poc_details: walkinPoc.trim() || null,
                  walkin_documents_required: docsList,
                  apply_url: walkinApplyUrl.trim() || null,
                  source_post_url: walkinSourceUrl.trim() || null,
                }),
              });
              const data = await res.json().catch(() => ({}));
              if (!res.ok) throw new Error(data?.detail || "Failed to publish walk-in drive");
              pushToast({
                type: "success",
                title: "Walk-in Drive Published",
                description: `${data.company_name} — ${data.title} (${data.walkin_date}) is now live.`,
              });
              setWalkinModalOpen(false);
              setWalkinCompanyName("");
              setWalkinTitle("");
              setWalkinVenue("");
              setWalkinPoc("");
              setWalkinApplyUrl("");
              setWalkinSourceUrl("");
              await loadAll();
            } catch (err) {
              pushToast({
                type: "error",
                title: "Publish Failed",
                description: err instanceof Error ? err.message : "Could not publish drive",
              });
            } finally {
              setSavingWalkin(false);
            }
          }}
          className="space-y-3.5"
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-bold text-slate-700">Company Name</label>
              <input
                type="text"
                required
                value={walkinCompanyName}
                onChange={(e) => setWalkinCompanyName(e.target.value)}
                placeholder="e.g., Razorpay, Infosys, MobiKwik"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700">Role Title</label>
              <input
                type="text"
                required
                value={walkinTitle}
                onChange={(e) => setWalkinTitle(e.target.value)}
                placeholder="e.g., SDE II - Backend (Walk-in Drive)"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-bold text-slate-700">Drive Date</label>
              <input
                type="date"
                required
                value={walkinDate}
                onChange={(e) => setWalkinDate(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700">City</label>
              <input
                type="text"
                required
                value={walkinCity}
                onChange={(e) => setWalkinCity(e.target.value)}
                placeholder="Bengaluru"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700">Experience Range</label>
              <input
                type="text"
                value={walkinExpRange}
                onChange={(e) => setWalkinExpRange(e.target.value)}
                placeholder="2-5 yrs"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-bold text-slate-700">Reporting Time Slot</label>
              <input
                type="text"
                required
                value={walkinTimeSlot}
                onChange={(e) => setWalkinTimeSlot(e.target.value)}
                placeholder="10:00 AM - 2:00 PM IST"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700">HR Reference / POC (Optional)</label>
              <input
                type="text"
                value={walkinPoc}
                onChange={(e) => setWalkinPoc(e.target.value)}
                placeholder="HR Priya / WALKIN-DEC20"
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700">Full Venue Address</label>
            <textarea
              required
              rows={2}
              value={walkinVenue}
              onChange={(e) => setWalkinVenue(e.target.value)}
              placeholder="Tower B, EcoSpace Business Park, Outer Ring Road, Bellandur, Bengaluru"
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700">
              Required Documents (one per line)
            </label>
            <textarea
              rows={3}
              value={walkinDocs}
              onChange={(e) => setWalkinDocs(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-xs focus:border-amber-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-bold text-slate-700">
                Drive Registration / Portal URL (Optional)
              </label>
              <input
                type="url"
                value={walkinApplyUrl}
                onChange={(e) => setWalkinApplyUrl(e.target.value)}
                placeholder="https://..."
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700">
                Original LinkedIn Post URL (Optional)
              </label>
              <input
                type="url"
                value={walkinSourceUrl}
                onChange={(e) => setWalkinSourceUrl(e.target.value)}
                placeholder="https://www.linkedin.com/posts/..."
                className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-amber-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={savingWalkin}
              onClick={() => setWalkinModalOpen(false)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={savingWalkin}
              className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
            >
              {savingWalkin ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Calendar className="h-3.5 w-3.5" />
              )}
              Publish Walk-in Drive
            </button>
          </div>
        </form>
      </Modal>

      {/* Paste LinkedIn Post (AI Extract) Modal */}
      <Modal
        open={linkedinModalOpen}
        onClose={() => !parsingLinkedin && setLinkedinModalOpen(false)}
        title="Paste LinkedIn Hiring Post (AI Extract)"
        subtitle="Converts messy recruiter LinkedIn posts into structured Walk-in Drives with resolved dates, venue, city, and HR POC."
        maxWidthClass="max-w-xl"
      >
        <div className="space-y-4">
          <div>
            <label className="block text-xs font-bold text-slate-700">
              LinkedIn Post URL (Optional)
            </label>
            <input
              type="url"
              value={linkedinPostUrl}
              onChange={(e) => setLinkedinPostUrl(e.target.value)}
              placeholder="https://www.linkedin.com/posts/..."
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700">
              Raw LinkedIn Post Text
            </label>
            <textarea
              rows={6}
              value={linkedinRawText}
              onChange={(e) => setLinkedinRawText(e.target.value)}
              placeholder={"🚀 Urgent Mega Walk-In Drive at Razorpay Bengaluru!\nRole: Senior Backend Engineer (3-6 yrs)\nWhen: This Saturday, 10 AM - 2 PM IST\nVenue: SJR Cyber, Koramangala, Bengaluru\nContact: priya.hr@razorpay.com"}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-800 focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
          </div>

          {parsedValidationErrors.length > 0 && (
            <div className="rounded-2xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-900">
              <div className="font-bold">Validation Checks Failed</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px]">
                {parsedValidationErrors.map((errMsg) => (
                  <li key={errMsg}>{errMsg}</li>
                ))}
              </ul>
            </div>
          )}

          {parsedPreview && (
            <div className={`rounded-2xl border p-3.5 text-xs ${parsedValidationErrors.length > 0 ? "border-amber-200 bg-amber-50/70 text-amber-950" : "border-emerald-200 bg-emerald-50/70 text-emerald-950"}`}>
              <div className="flex items-center justify-between font-bold">
                <span>Extracted Walk-in Preview</span>
                <Badge variant="emerald">{parsedPreview.walkin_city}</Badge>
              </div>
              <div className="mt-2 grid grid-cols-2 gap-2 text-[11px]">
                <div>
                  <span className="text-emerald-700">Company:</span>{" "}
                  <strong>{parsedPreview.company_name}</strong>
                </div>
                <div>
                  <span className="text-emerald-700">Role:</span>{" "}
                  <strong>{parsedPreview.title}</strong>
                </div>
                <div>
                  <span className="text-emerald-700">Drive Date:</span>{" "}
                  <strong className="font-mono">{parsedPreview.walkin_date}</strong>
                </div>
                <div>
                  <span className="text-emerald-700">Time Slot:</span>{" "}
                  <strong>{parsedPreview.walkin_time_slot}</strong>
                </div>
                <div>
                  <span className="text-emerald-700">Experience:</span>{" "}
                  <strong>{parsedPreview.experience_label ?? `${parsedPreview.min_experience_years}+ yrs`}</strong>
                </div>
                <div>
                  <span className="text-emerald-700">HR Contact:</span>{" "}
                  <strong>{parsedPreview.walkin_poc_details || "—"}</strong>
                </div>
              </div>
              <div className="mt-1.5 text-[11px]">
                <span className="text-emerald-700">Venue:</span> {parsedPreview.walkin_venue}
              </div>
            </div>
          )}

          <div className="flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={parsingLinkedin}
              onClick={() => setLinkedinModalOpen(false)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={parsingLinkedin || linkedinRawText.trim().length < 15}
              onClick={async () => {
                setParsingLinkedin(true);
                try {
                  const res = await authFetch("/api/v1/admin/parse-linkedin-walkin", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                      raw_post_text: linkedinRawText.trim(),
                      source_post_url: linkedinPostUrl.trim() || null,
                      auto_publish: false,
                    }),
                  });
                  const data = await res.json().catch(() => ({}));
                  if (!res.ok) throw new Error(data?.detail || "Extraction failed");
                  setParsedPreview(data.parsed);
                  setParsedValidationErrors(Array.isArray(data.validation_errors) ? data.validation_errors : []);
                } catch (err) {
                  pushToast({
                    type: "error",
                    title: "Preview Failed",
                    description: err instanceof Error ? err.message : "Could not parse post",
                  });
                } finally {
                  setParsingLinkedin(false);
                }
              }}
              className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
            >
              Preview Extracted Fields
            </button>
            <button
              type="button"
              disabled={parsingLinkedin || linkedinRawText.trim().length < 15}
              onClick={async () => {
                setParsingLinkedin(true);
                try {
                  const res = await authFetch("/api/v1/admin/parse-linkedin-walkin", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                      raw_post_text: linkedinRawText.trim(),
                      source_post_url: linkedinPostUrl.trim() || null,
                      auto_publish: true,
                    }),
                  });
                  const data = await res.json().catch(() => ({}));
                  if (!res.ok) throw new Error(data?.detail || "Publish failed");
                  pushToast({
                    type: "success",
                    title: "LinkedIn Walk-in Published",
                    description: `${data.parsed.company_name} — ${data.parsed.title} (${data.parsed.walkin_date}) is live on /walk-ins.`,
                  });
                  setLinkedinModalOpen(false);
                  setLinkedinRawText("");
                  setLinkedinPostUrl("");
                  setParsedPreview(null);
                  setParsedValidationErrors([]);
                  await loadAll();
                } catch (err) {
                  pushToast({
                    type: "error",
                    title: "Publish Failed",
                    description: err instanceof Error ? err.message : "Could not publish drive",
                  });
                } finally {
                  setParsingLinkedin(false);
                }
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {parsingLinkedin ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              Extract &amp; Publish Walk-in Drive
            </button>
          </div>
        </div>
      </Modal>

      <Modal
        open={Boolean(editingWalkinDrive)}
        onClose={() => !savingWalkinEdit && setEditingWalkinDrive(null)}
        title="Edit Walk-in Drive"
        subtitle={
          editingWalkinDrive
            ? `${editingWalkinDrive.company_name} • Physical venue and upcoming date required.`
            : ""
        }
        maxWidthClass="max-w-lg"
      >
        <form
          onSubmit={async (e: FormEvent) => {
            e.preventDefault();
            if (!editingWalkinDrive) return;
            setSavingWalkinEdit(true);
            try {
              const res = await authFetch(
                `/api/v1/admin/walkins/${editingWalkinDrive.id}`,
                {
                  method: "PATCH",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    title: editWalkinTitle.trim(),
                    walkin_date: editWalkinDate || null,
                    walkin_time_slot: editWalkinTimeSlot.trim() || null,
                    walkin_city: editWalkinCity.trim() || null,
                    walkin_venue: editWalkinVenue.trim() || null,
                    walkin_poc_details: editWalkinPoc.trim() || null,
                    experience_min_years: Number(editWalkinExpMin || 0),
                    experience_max_years:
                      editWalkinExpMax.trim() !== "" ? Number(editWalkinExpMax) : null,
                    source_post_url: editWalkinSourceUrl.trim() || null,
                  }),
                }
              );
              const data = await res.json().catch(() => ({}));
              if (!res.ok) throw new Error(data?.detail || "Failed to update walk-in");
              pushToast({
                type: "success",
                title: "Walk-in Drive Updated",
                description: `${editWalkinTitle.trim()} updated.`,
              });
              setEditingWalkinDrive(null);
              await loadAll();
            } catch (err) {
              pushToast({
                type: "error",
                title: "Update Failed",
                description: err instanceof Error ? err.message : "Could not update walk-in",
              });
            } finally {
              setSavingWalkinEdit(false);
            }
          }}
          className="space-y-3"
        >
          <div>
            <label className="text-xs font-bold text-slate-700">Role Title</label>
            <input
              type="text"
              required
              value={editWalkinTitle}
              onChange={(e) => setEditWalkinTitle(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-bold text-slate-700">Drive Date</label>
              <input
                type="date"
                required
                value={editWalkinDate}
                onChange={(e) => setEditWalkinDate(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="text-xs font-bold text-slate-700">Time Slot</label>
              <input
                type="text"
                value={editWalkinTimeSlot}
                onChange={(e) => setEditWalkinTimeSlot(e.target.value)}
                placeholder="10:00 AM – 2:00 PM IST"
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="text-xs font-bold text-slate-700">City</label>
              <input
                type="text"
                required
                value={editWalkinCity}
                onChange={(e) => setEditWalkinCity(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="text-xs font-bold text-slate-700">Min Exp (yrs)</label>
              <input
                type="number"
                min={0}
                max={30}
                value={editWalkinExpMin}
                onChange={(e) => setEditWalkinExpMin(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="text-xs font-bold text-slate-700">Max Exp (yrs)</label>
              <input
                type="number"
                min={0}
                max={40}
                value={editWalkinExpMax}
                onChange={(e) => setEditWalkinExpMax(e.target.value)}
                placeholder="Optional"
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>
          <div>
            <label className="text-xs font-bold text-slate-700">Physical Venue Address</label>
            <textarea
              rows={2}
              required
              value={editWalkinVenue}
              onChange={(e) => setEditWalkinVenue(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-bold text-slate-700">HR POC / Ref Code</label>
              <input
                type="text"
                value={editWalkinPoc}
                onChange={(e) => setEditWalkinPoc(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="text-xs font-bold text-slate-700">Original Post URL</label>
              <input
                type="url"
                value={editWalkinSourceUrl}
                onChange={(e) => setEditWalkinSourceUrl(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
            <button
              type="button"
              disabled={savingWalkinEdit}
              onClick={() => setEditingWalkinDrive(null)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={savingWalkinEdit}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {savingWalkinEdit && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Save Changes
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={walkinBulkModalOpen}
        onClose={() => !parsingWalkinBulk && setWalkinBulkModalOpen(false)}
        title="Bulk Paste Walk-in Posts (10–50 Posts)"
        subtitle="Paste multiple LinkedIn or WhatsApp walk-in announcements separated by '---' or blank lines."
        maxWidthClass="max-w-2xl"
      >
        <div className="space-y-4">
          <textarea
            rows={10}
            value={walkinBulkRawText}
            onChange={(e) => setWalkinBulkRawText(e.target.value)}
            placeholder={
              "Walk-In Drive at Infosys Bengaluru!\nRole: Java Microservices Developer (3-5 yrs)\nDate: Mon-Fri, 10 AM - 2 PM IST\nVenue: Electronics City Phase 1, Bengaluru\n---\nMega Hiring Drive at Tech Mahindra Hyderabad\nRole: QA Automation Engineer (2-4 yrs)\nDate: This Saturday, 10 AM - 3 PM IST\nVenue: Bahadurpally Campus, Hitec City, Hyderabad"
            }
            className="w-full rounded-xl border border-slate-200 bg-slate-50 p-3 font-mono text-xs text-slate-900 focus:border-emerald-500 focus:bg-white focus:outline-none"
          />

          {walkinBulkResult && (
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-3.5 text-xs text-emerald-950">
              <div className="font-bold">
                Bulk Extraction Complete: {walkinBulkResult.valid_published}/{walkinBulkResult.total_posts_detected} published (
                {walkinBulkResult.new_inserted} new, {walkinBulkResult.updated} updated, {walkinBulkResult.skipped_count} skipped)
              </div>
              {walkinBulkResult.rejection_reasons.length > 0 && (
                <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11px] text-amber-900">
                  {walkinBulkResult.rejection_reasons.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
            <button
              type="button"
              disabled={parsingWalkinBulk}
              onClick={() => setWalkinBulkModalOpen(false)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
            >
              Close
            </button>
            <button
              type="button"
              disabled={parsingWalkinBulk || walkinBulkRawText.trim().length < 20}
              onClick={async () => {
                setParsingWalkinBulk(true);
                setWalkinBulkResult(null);
                try {
                  const res = await authFetch("/api/v1/admin/parse-bulk-walkins", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ raw_bulk_text: walkinBulkRawText.trim() }),
                  });
                  const data = await res.json().catch(() => ({}));
                  if (!res.ok) throw new Error(data?.detail || "Bulk extraction failed");
                  setWalkinBulkResult(data);
                  pushToast({
                    type: "success",
                    title: "Bulk Walk-ins Published",
                    description: `${data.valid_published} drives published live to /walk-ins.`,
                  });
                  await loadAll();
                } catch (err) {
                  pushToast({
                    type: "error",
                    title: "Bulk Parse Failed",
                    description: err instanceof Error ? err.message : "Could not process bulk posts",
                  });
                } finally {
                  setParsingWalkinBulk(false);
                }
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              {parsingWalkinBulk ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <UploadCloud className="h-3.5 w-3.5" />
              )}
              Extract &amp; Publish All Valid Posts
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
