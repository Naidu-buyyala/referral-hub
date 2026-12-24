import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Bell,
  Briefcase,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Clock,
  Copy,
  ExternalLink,
  Filter,
  Link2,
  Loader2,
  Lock,
  MapPin,
  MessageSquareText,
  Plus,
  Search,
  Share2,
  Sparkles,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import CompanyInsightsPanel from "../components/CompanyInsightsPanel";
import CustomJobRequestModal from "../components/CustomJobRequestModal";
import ProUpgradeModal from "../components/ProUpgradeModal";
import RequestReferralModal from "../components/RequestReferralModal";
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
  CompanyDemandOut,
  HydrateDescriptionResponse,
  JobCardOut,
  JobDetailOut,
  JobsFacetsResponse,
  PaginatedJobsResponse,
  SortByOption,
  SupportedCompanyOut,
} from "../types/job";

const EXPERIENCE_PRESETS = [
  { id: "0-2", label: "0–2 yrs", expMin: 0, expMax: 2 },
  { id: "2-5", label: "2–5 yrs", expMin: 2, expMax: 5 },
  { id: "5-8", label: "5–8 yrs", expMin: 5, expMax: 8 },
  { id: "8+", label: "8+ yrs", expMin: 8, expMax: undefined },
] as const;

const SORT_OPTIONS: { value: SortByOption; label: string }[] = [
  { value: "newest", label: "Newest First" },
  { value: "company_asc", label: "Company (A–Z)" },
  { value: "title_asc", label: "Title (A–Z)" },
  { value: "exp_asc", label: "Experience: Low to High" },
  { value: "exp_desc", label: "Experience: High to Low" },
];

interface VerifiedJobsPageProps {
  initialCompanyFilter?: string | null;
  onConsumeInitialCompany?: () => void;
  onNavigate: (path: string) => void;
}

function buildCheckoutUrl(job: {
  id: string;
  company_name: string;
  external_job_id?: string | null;
}): string {
  return `/referrals/checkout?orgName=${encodeURIComponent(job.company_name)}&externalJobId=${encodeURIComponent(job.external_job_id || String(job.id))}`;
}

function formatRelativeDate(iso: string | null): string {
  if (!iso) return "Recently posted";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const diffDays = Math.floor((Date.now() - dt.getTime()) / (1000 * 60 * 60 * 24));
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "1d ago";
  if (diffDays < 30) return `${diffDays}d ago`;
  return dt.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

function CollapsibleSection({
  title,
  defaultOpen = true,
  children,
}: {
  title: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="border-t border-slate-100 pt-4">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between text-left text-xs font-bold tracking-wider text-slate-500 uppercase hover:text-slate-800"
      >
        <span>{title}</span>
        {open ? (
          <ChevronUp className="h-3.5 w-3.5 text-slate-400" />
        ) : (
          <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
        )}
      </button>
      {open && <div className="mt-2.5">{children}</div>}
    </div>
  );
}

export default function VerifiedJobsPage({
  initialCompanyFilter,
  onConsumeInitialCompany,
  onNavigate,
}: VerifiedJobsPageProps) {
  const { user, authFetch } = useAuth();
  const { pushToast } = useToast();
  const searchRef = useRef<HTMLInputElement>(null);

  const [searchInput, setSearchInput] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("company_or_role") || params.get("q") || "";
  });
  const [debouncedQuery, setDebouncedQuery] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return (params.get("company_or_role") || params.get("q") || "").trim();
  });
  const [useWalletReapply] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("use_wallet") === "true";
  });
  const [selectedCompanies, setSelectedCompanies] = useState<string[]>(() => {
    if (initialCompanyFilter) return [initialCompanyFilter];
    const params = new URLSearchParams(window.location.search);
    return params.getAll("companies").filter(Boolean);
  });
  const [selectedRoles, setSelectedRoles] = useState<string[]>(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    return p.getAll("roles").filter(Boolean);
  });
  const [selectedLocations, setSelectedLocations] = useState<string[]>(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    return p.getAll("locations").filter(Boolean);
  });
  const [selectedWorkplaces, setSelectedWorkplaces] = useState<string[]>(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    return p.getAll("workplace_type").filter(Boolean);
  });
  const [selectedSkills, setSelectedSkills] = useState<string[]>(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    return p.getAll("skills").filter(Boolean);
  });
  const [selectedExpPreset, setSelectedExpPreset] = useState<string | null>(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    return p.get("exp") || null;
  });
  const [shortlistOnly, setShortlistOnly] = useState(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    return p.get("shortlist") === "true";
  });
  const [isPro, setIsPro] = useState(false);
  const [proModalOpen, setProModalOpen] = useState(false);
  const [postedWithinDays, setPostedWithinDays] = useState<30 | 60>(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    return p.get("days") === "60" ? 60 : 30;
  });
  const [sortBy, setSortBy] = useState<SortByOption>(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    return (p.get("sort") as SortByOption) || "newest";
  });
  const [page, setPage] = useState(() => {
    const p = new URLSearchParams(window.location.search || sessionStorage.getItem("referhub_jobs_filters") || "");
    const num = Number(p.get("page") || 1);
    return Number.isFinite(num) && num >= 1 ? num : 1;
  });
  const [companyFilterQuery, setCompanyFilterQuery] = useState("");
  const [cityFilterQuery, setCityFilterQuery] = useState("");

  const [companiesDirectory, setCompaniesDirectory] = useState<SupportedCompanyOut[]>([]);
  const [searchedCompanies, setSearchedCompanies] = useState<SupportedCompanyOut[]>([]);
  const [facets, setFacets] = useState<JobsFacetsResponse | null>(null);
  const [jobsData, setJobsData] = useState<PaginatedJobsResponse | null>(null);
  const [loadingJobs, setLoadingJobs] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!user) {
      setIsPro(false);
      setShortlistOnly(false);
      return;
    }
    let active = true;
    authFetch("/api/v1/subscriptions/me")
      .then((res) => (res.ok ? res.json() : null))
      .then((d) => {
        if (active && d) setIsPro(Boolean(d.is_pro));
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [user, authFetch]);

  const [detailJob, setDetailJob] = useState<JobDetailOut | null>(null);
  const [detailTab, setDetailTab] = useState<"details" | "insights">("details");
  const [aboutExpanded, setAboutExpanded] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [hydratingDetail, setHydratingDetail] = useState(false);
  const [detailDemand, setDetailDemand] = useState<CompanyDemandOut | null>(null);
  const [requestingUnlock, setRequestingUnlock] = useState(false);
  const [referralModalJobId, setReferralModalJobId] = useState<string | null>(null);
  const [customJobModalOpen, setCustomJobModalOpen] = useState(false);
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);

  useEffect(() => {
    if (initialCompanyFilter) {
      setSelectedCompanies([initialCompanyFilter]);
      onConsumeInitialCompany?.();
    }
  }, [initialCompanyFilter, onConsumeInitialCompany]);

  // Press "/" to focus search input
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        e.key === "/" &&
        document.activeElement?.tagName !== "INPUT" &&
        document.activeElement?.tagName !== "TEXTAREA"
      ) {
        e.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(searchInput.trim());
    }, 220);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  // Persist active filters to URL query string (replaceState) & sessionStorage
  useEffect(() => {
    const sp = new URLSearchParams();
    if (debouncedQuery) sp.set("q", debouncedQuery);
    selectedCompanies.forEach((c) => sp.append("companies", c));
    selectedRoles.forEach((r) => sp.append("roles", r));
    selectedLocations.forEach((l) => sp.append("locations", l));
    selectedWorkplaces.forEach((w) => sp.append("workplace_type", w));
    selectedSkills.forEach((s) => sp.append("skills", s));
    if (selectedExpPreset) sp.set("exp", selectedExpPreset);
    if (shortlistOnly) sp.set("shortlist", "true");
    if (postedWithinDays !== 30) sp.set("days", String(postedWithinDays));
    if (sortBy !== "newest") sp.set("sort", sortBy);
    if (page > 1) sp.set("page", String(page));
    const qs = sp.toString();
    sessionStorage.setItem("referhub_jobs_filters", qs);
    const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
    if (`${window.location.pathname}${window.location.search}` !== nextUrl) {
      window.history.replaceState({}, "", nextUrl);
    }
  }, [
    debouncedQuery,
    selectedCompanies,
    selectedRoles,
    selectedLocations,
    selectedWorkplaces,
    selectedSkills,
    selectedExpPreset,
    shortlistOnly,
    postedWithinDays,
    sortBy,
    page,
  ]);

  const filtersMountedRef = useRef(false);
  useEffect(() => {
    if (!filtersMountedRef.current) {
      filtersMountedRef.current = true;
      return;
    }
    setPage(1);
  }, [
    debouncedQuery,
    selectedCompanies,
    selectedRoles,
    selectedLocations,
    selectedWorkplaces,
    selectedSkills,
    selectedExpPreset,
    shortlistOnly,
    postedWithinDays,
    sortBy,
  ]);

  useEffect(() => {
    let active = true;
    async function loadMeta() {
      try {
        const [cRes, fRes] = await Promise.all([
          fetch(apiUrl("/api/v1/companies?limit=5000&has_active_jobs=true")),
          fetch(apiUrl(`/api/v1/jobs/facets?posted_within_days=${postedWithinDays}`)),
        ]);
        if (cRes.ok && active) {
          const compData: SupportedCompanyOut[] = await cRes.json();
          if (Array.isArray(compData)) setCompaniesDirectory(compData);
        }
        if (fRes.ok && active) {
          const data: JobsFacetsResponse = await fRes.json();
          setFacets(data);
        }
      } catch {
        // main jobs query displays error
      }
    }
    loadMeta();
    const onFocusRefresh = () => {
      if (document.visibilityState === "visible") {
        loadMeta();
      }
    };
    window.addEventListener("focus", onFocusRefresh);
    document.addEventListener("visibilitychange", onFocusRefresh);
    return () => {
      active = false;
      window.removeEventListener("focus", onFocusRefresh);
      document.removeEventListener("visibilitychange", onFocusRefresh);
    };
  }, [postedWithinDays]);

  useEffect(() => {
    const q = companyFilterQuery.trim();
    if (!q) {
      setSearchedCompanies([]);
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      const qs = new URLSearchParams({
        search: q,
        limit: "100",
        offset: "0",
        has_active_jobs: "true",
      });
      fetch(apiUrl(`/api/v1/companies?${qs.toString()}`))
        .then((r) => (r.ok ? r.json() : null))
        .then((data: SupportedCompanyOut[] | null) => {
          if (active && Array.isArray(data)) setSearchedCompanies(data);
        })
        .catch(() => {});
    }, 300);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [companyFilterQuery]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    async function loadJobs() {
      setLoadingJobs(true);
      setErrorMsg(null);
      try {
        const params = new URLSearchParams();
        if (debouncedQuery) params.set("q", debouncedQuery);
        for (const c of selectedCompanies) params.append("companies", c);
        for (const r of selectedRoles) params.append("roles", r);
        for (const l of selectedLocations) params.append("locations", l);
        for (const w of selectedWorkplaces) params.append("workplace_types", w);
        for (const s of selectedSkills) params.append("skills", s);

        const expPreset = EXPERIENCE_PRESETS.find((p) => p.id === selectedExpPreset);
        if (expPreset) {
          params.set("exp_min", String(expPreset.expMin));
          if (expPreset.expMax !== undefined) {
            params.set("exp_max", String(expPreset.expMax));
          }
        }

        params.set("posted_within_days", String(postedWithinDays));
        if (shortlistOnly) params.set("shortlist_only", "true");
        params.set("sort_by", sortBy);
        params.set("page", String(page));
        params.set("page_size", "50");

        const fetchJobsOnce = () =>
          user
            ? authFetch(`/api/v1/jobs?${params.toString()}`, {
                signal: controller.signal,
              })
            : fetch(apiUrl(`/api/v1/jobs?${params.toString()}`), {
                signal: controller.signal,
              });
        let res = await fetchJobsOnce();
        if (
          !res.ok &&
          (res.status === 500 || res.status === 502 || res.status === 503) &&
          !controller.signal.aborted
        ) {
          await new Promise((r) => setTimeout(r, 1200));
          res = await fetchJobsOnce();
        }
        if (!res.ok) {
          let detail = `HTTP ${res.status} while fetching jobs`;
          try {
            const errJson = await res.json();
            if (errJson?.detail) detail = String(errJson.detail);
          } catch {
            if (res.status === 500 || res.status === 502 || res.status === 503) {
              detail = "Backend API is restarting or unavailable (port 8000). Please try again in a few seconds.";
            }
          }
          throw new Error(detail);
        }
        const data: PaginatedJobsResponse = await res.json();
        if (active) setJobsData(data);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (active) {
          setErrorMsg(
            err instanceof Error
              ? err.message
              : "Failed to load jobs."
          );
        }
      } finally {
        if (active) setLoadingJobs(false);
      }
    }

    loadJobs();
    return () => {
      active = false;
      controller.abort();
    };
  }, [
    debouncedQuery,
    selectedCompanies,
    selectedRoles,
    selectedLocations,
    selectedWorkplaces,
    selectedSkills,
    selectedExpPreset,
    shortlistOnly,
    postedWithinDays,
    sortBy,
    page,
    user?.id,
    user?.candidate_profile?.total_experience_years,
  ]);

  function toggleValue(
    list: string[],
    value: string,
    setter: (next: string[]) => void
  ) {
    if (list.includes(value)) {
      setter(list.filter((item) => item !== value));
    } else {
      setter([...list, value]);
    }
  }

  function clearAllFilters() {
    setSearchInput("");
    setDebouncedQuery("");
    setCompanyFilterQuery("");
    setCityFilterQuery("");
    setSelectedCompanies([]);
    setSelectedRoles([]);
    setSelectedLocations([]);
    setSelectedWorkplaces([]);
    setSelectedSkills([]);
    setSelectedExpPreset(null);
    setShortlistOnly(false);
    setPostedWithinDays(30);
    setSortBy("newest");
  }

  const activeFilterPills = useMemo(() => {
    const pills: { key: string; label: string; onRemove: () => void }[] = [];
    if (debouncedQuery) {
      pills.push({
        key: `q-${debouncedQuery}`,
        label: `Search: "${debouncedQuery}"`,
        onRemove: () => {
          setSearchInput("");
          setDebouncedQuery("");
        },
      });
    }
    for (const c of selectedCompanies) {
      pills.push({
        key: `c-${c}`,
        label: c,
        onRemove: () => toggleValue(selectedCompanies, c, setSelectedCompanies),
      });
    }
    for (const r of selectedRoles) {
      pills.push({
        key: `r-${r}`,
        label: r,
        onRemove: () => toggleValue(selectedRoles, r, setSelectedRoles),
      });
    }
    for (const l of selectedLocations) {
      pills.push({
        key: `l-${l}`,
        label: l,
        onRemove: () => toggleValue(selectedLocations, l, setSelectedLocations),
      });
    }
    for (const w of selectedWorkplaces) {
      pills.push({
        key: `w-${w}`,
        label: w,
        onRemove: () => toggleValue(selectedWorkplaces, w, setSelectedWorkplaces),
      });
    }
    if (selectedExpPreset) {
      const preset = EXPERIENCE_PRESETS.find((p) => p.id === selectedExpPreset);
      pills.push({
        key: `exp-${selectedExpPreset}`,
        label: `Exp: ${preset?.label ?? selectedExpPreset}`,
        onRemove: () => setSelectedExpPreset(null),
      });
    }
    if (shortlistOnly) {
      const exp = user?.candidate_profile?.total_experience_years;
      pills.push({
        key: "shortlist-only",
        label: exp && exp > 0 ? `Resume Shortlist (${exp} yrs ±1 & role)` : "Resume Shortlist (role match)",
        onRemove: () => setShortlistOnly(false),
      });
    }
    if (postedWithinDays !== 30) {
      pills.push({
        key: `days-${postedWithinDays}`,
        label: `Last ${postedWithinDays} days`,
        onRemove: () => setPostedWithinDays(30),
      });
    }
    for (const s of selectedSkills) {
      pills.push({
        key: `s-${s}`,
        label: s,
        onRemove: () => toggleValue(selectedSkills, s, setSelectedSkills),
      });
    }
    return pills;
  }, [
    debouncedQuery,
    selectedCompanies,
    selectedRoles,
    selectedLocations,
    selectedWorkplaces,
    selectedExpPreset,
    shortlistOnly,
    postedWithinDays,
    selectedSkills,
  ]);

  async function openJobDetail(
    jobId: string,
    initialTab: "details" | "insights" = "details"
  ) {
    setDetailTab(initialTab);
    setAboutExpanded(false);
    setLoadingDetail(true);
    setHydratingDetail(false);
    setDetailDemand(null);
    try {
      const res = await fetch(apiUrl(`/api/v1/jobs/${jobId}`));
      if (res.ok) {
        const data: JobDetailOut = await res.json();
        setDetailJob(data);
        if (data.verified_referrers_count === 0) {
          const fetcher = user ? authFetch : (u: string) => fetch(apiUrl(u));
          fetcher(`/api/v1/companies/${data.company_id}/demand-count`)
            .then((r) => (r.ok ? r.json() : null))
            .then((dem: CompanyDemandOut | null) => {
              if (dem) setDetailDemand(dem);
            })
            .catch(() => {});
        }
      }
    } finally {
      setLoadingDetail(false);
    }
  }

  // Open the Details drawer directly when navigated with ?jobId=<uuid> (e.g. from Landing Page)
  const openedInitialJobRef = useRef<string | null>(null);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const targetJobId = params.get("jobId");
    if (targetJobId && openedInitialJobRef.current !== targetJobId) {
      openedInitialJobRef.current = targetJobId;
      void openJobDetail(targetJobId, "details");
    }
  }, []);

  // Lazy-hydrate full posting description when the details drawer opens for a stub/empty row
  useEffect(() => {
    if (!detailJob || !detailJob.needs_description_hydration) return;
    let active = true;
    const jobId = detailJob.id;
    const controller = new AbortController();
    setHydratingDetail(true);

    fetch(apiUrl(`/api/v1/jobs/${jobId}/hydrate-description`), {
      method: "POST",
      signal: controller.signal,
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: HydrateDescriptionResponse | null) => {
        if (!active) return;
        setDetailJob((prev) => {
          if (!prev || prev.id !== jobId) return prev;
          if (data && data.hydrated && data.description) {
            return {
              ...prev,
              description: data.description,
              about_description: data.description,
              skills:
                data.required_skills.length > 0
                  ? data.required_skills
                  : prev.skills,
              qualifications:
                data.qualifications.length > 0
                  ? data.qualifications
                  : prev.qualifications,
              experience_min_years:
                data.min_experience_years ?? prev.experience_min_years,
              experience_label:
                data.experience_label ?? prev.experience_label,
              needs_description_hydration: false,
            };
          }
          return { ...prev, needs_description_hydration: false };
        });
      })
      .catch(() => {
        if (active) {
          setDetailJob((prev) =>
            prev && prev.id === jobId
              ? { ...prev, needs_description_hydration: false }
              : prev
          );
        }
      })
      .finally(() => {
        if (active) setHydratingDetail(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [detailJob?.id, detailJob?.needs_description_hydration]);

  async function handleRequestCompanyReferrer(companyId: string) {
    if (!user) {
      onNavigate("/login");
      return;
    }
    setRequestingUnlock(true);
    try {
      const res = await authFetch(`/api/v1/companies/${companyId}/request-referrer`, {
        method: "POST",
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json?.detail || "Could not join company waitlist");
      setDetailDemand(json as CompanyDemandOut);
      pushToast({
        type: "success",
        title: "Waitlist Alert Active",
        description: `We'll notify you as soon as a verified ${json.company_name} referrer joins ReferHub.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Waitlist Request Failed",
        description: err instanceof Error ? err.message : "Could not join waitlist",
      });
    } finally {
      setRequestingUnlock(false);
    }
  }

  function fullInviteUrl(relPath: string | null | undefined, slug: string): string {
    const path = relPath || `/join-referrer?company=${slug}${user ? `&ref=${user.id}` : ""}`;
    return `${window.location.origin}${path}`;
  }

  const totalDbJobsEmpty =
    facets !== null &&
    facets.companies.reduce((acc, item) => acc + item.count, 0) === 0;

  return (
    <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
      {/* Search & Sort Header (sticky on tablet/desktop) */}
      <Card padding="md" className="z-20 backdrop-blur-md md:sticky md:top-[68px]">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h1 className="font-heading text-xl font-extrabold tracking-tight text-slate-950 sm:text-2xl">
              Verified India Openings
            </h1>
            <p className="text-xs text-slate-500">
              Direct referrals with 24-hour SLA protection across Tier-1 portals
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 self-start sm:self-center">

            <button
              type="button"
              onClick={() => {
                if (!user) {
                  onNavigate("/login");
                  return;
                }
                if (!isPro) {
                  setProModalOpen(true);
                  return;
                }
                setShortlistOnly((prev) => !prev);
              }}
              title={
                isPro
                  ? "Filter jobs matching your resume"
                  : "Upgrade to ReferHub Pro (₹49/mo) to unlock Resume Shortlist"
              }
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                !isPro
                  ? "border-slate-200 bg-slate-100 text-slate-500 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
                  : shortlistOnly
                    ? "border-emerald-600 bg-emerald-600 text-white shadow-2xs"
                    : "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
              }`}
            >
              {isPro ? (
                <Sparkles className="h-3.5 w-3.5" />
              ) : (
                <Lock className="h-3.5 w-3.5" />
              )}
              Resume Shortlist
              {!isPro && (
                <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-bold text-indigo-700">
                  Pro
                </span>
              )}
            </button>
            <select
              aria-label="Freshness window"
              value={postedWithinDays}
              onChange={(e) => setPostedWithinDays(Number(e.target.value) as 30 | 60)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 focus:border-indigo-500 focus:outline-none"
            >
              <option value={30}>Last 30 days</option>
              <option value={60}>Last 60 days</option>
            </select>
          </div>
        </div>

        <div className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              ref={searchRef}
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search role, skill, city, or company..."
              className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pr-16 pl-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
            {searchInput ? (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => {
                  setSearchInput("");
                  setDebouncedQuery("");
                }}
                className="absolute top-1/2 right-3 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : (
              <kbd className="pointer-events-none absolute top-1/2 right-3 hidden -translate-y-1/2 rounded-md border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-400 sm:inline-block">
                /
              </kbd>
            )}
          </div>

          <select
            aria-label="Sort jobs"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as SortByOption)}
            className="rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm font-medium text-slate-700 shadow-2xs focus:border-indigo-500 focus:outline-none"
          >
            {SORT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setCustomJobModalOpen(true)}
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2.5 text-sm font-semibold text-indigo-700 shadow-2xs transition hover:border-indigo-300 hover:bg-indigo-100"
          >
            <Plus className="h-4 w-4" />
            Submit Specific Job Link
          </button>
        </div>

        {activeFilterPills.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-3">
            <span className="text-[11px] font-semibold text-slate-400 uppercase">
              Active:
            </span>
            {activeFilterPills.map((pill) => (
              <button
                key={pill.key}
                type="button"
                onClick={pill.onRemove}
                className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700 transition hover:bg-indigo-100"
              >
                {pill.label}
                <X className="h-3 w-3" />
              </button>
            ))}
            <button
              type="button"
              onClick={clearAllFilters}
              className="ml-1 text-xs font-semibold text-slate-500 hover:text-slate-900 hover:underline"
            >
              Clear all
            </button>
          </div>
        )}
      </Card>

      {errorMsg && (
        <div className="mt-5 flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Mobile Filter Trigger Bar */}
      <div className="sticky top-[64px] z-20 mt-4 flex items-center justify-between gap-2 rounded-2xl border border-slate-200/90 bg-white/95 px-3.5 py-2.5 shadow-xs backdrop-blur-md lg:hidden">
        <button
          type="button"
          onClick={() => setMobileFiltersOpen(true)}
          className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white"
        >
          <Filter className="h-3.5 w-3.5" />
          Filters &amp; Companies
          {activeFilterPills.length > 0 && (
            <span className="rounded-full bg-indigo-500 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white tabular-nums">
              {activeFilterPills.length}
            </span>
          )}
        </button>
        {activeFilterPills.length > 0 && (
          <button
            type="button"
            onClick={clearAllFilters}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600"
          >
            Reset
          </button>
        )}
      </div>

      {/* Main Layout */}
      <div className="mt-5 grid grid-cols-1 gap-6 lg:mt-6 lg:grid-cols-12">
        {/* Left Faceted Sidebar (Desktop) / Slide-Over Drawer (Mobile) */}
        <aside
          className={
            mobileFiltersOpen
              ? "fixed inset-0 z-50 flex justify-end bg-slate-900/50 backdrop-blur-xs lg:static lg:z-auto lg:col-span-3 lg:block lg:bg-transparent lg:backdrop-blur-none"
              : "hidden lg:col-span-3 lg:block"
          }
          onClick={() => mobileFiltersOpen && setMobileFiltersOpen(false)}
        >
          <div
            className="flex h-full w-full max-w-sm flex-col overflow-y-auto bg-white p-4 pb-[max(1.5rem,env(safe-area-inset-bottom))] shadow-2xl lg:block lg:h-auto lg:max-w-none lg:bg-transparent lg:p-0 lg:shadow-none"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between border-b border-slate-100 pb-3 lg:hidden">
              <span className="font-heading text-base font-bold text-slate-950">
                Filters &amp; Companies
              </span>
              <button
                type="button"
                aria-label="Close filters"
                onClick={() => setMobileFiltersOpen(false)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <Card padding="md" className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Filter className="h-4 w-4 text-indigo-600" />
                Filters
              </div>
              {activeFilterPills.length > 0 && (
                <button
                  type="button"
                  onClick={clearAllFilters}
                  className="text-xs font-semibold text-indigo-600 hover:text-indigo-800"
                >
                  Reset
                </button>
              )}
            </div>

            <CollapsibleSection title="Experience">
              <div className="flex flex-wrap gap-1.5">
                {EXPERIENCE_PRESETS.map((preset) => {
                  const active = selectedExpPreset === preset.id;
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() =>
                        setSelectedExpPreset(active ? null : preset.id)
                      }
                      className={`rounded-lg border px-2.5 py-1 font-mono text-xs font-medium transition tabular-nums ${
                        active
                          ? "border-indigo-600 bg-indigo-600 text-white"
                          : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                      }`}
                    >
                      {preset.label}
                    </button>
                  );
                })}
              </div>
            </CollapsibleSection>

            <CollapsibleSection title="Company">
              <div className="space-y-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={companyFilterQuery}
                    onChange={(e) => setCompanyFilterQuery(e.target.value)}
                    placeholder="Filter companies..."
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pr-7 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                  {companyFilterQuery && (
                    <button
                      type="button"
                      aria-label="Clear company filter"
                      onClick={() => setCompanyFilterQuery("")}
                      className="absolute top-1/2 right-2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </div>

                {(() => {
                  const q = companyFilterQuery.trim();
                  const visible: SupportedCompanyOut[] = q
                    ? searchedCompanies
                    : companiesDirectory;

                  return (
                    <div className="space-y-2">
                      {!q && visible.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {visible.slice(0, 6).map((chip) => {
                            const activeChip = selectedCompanies.includes(chip.name);
                            return (
                              <button
                                key={`chip-${chip.slug}`}
                                type="button"
                                onClick={() =>
                                  toggleValue(
                                    selectedCompanies,
                                    chip.name,
                                    setSelectedCompanies
                                  )
                                }
                                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold transition ${
                                  activeChip
                                    ? "border-indigo-600 bg-indigo-600 text-white"
                                    : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                                }`}
                              >
                                {chip.name}
                              </button>
                            );
                          })}
                        </div>
                      )}
                      <div className="max-h-72 space-y-1 overflow-y-auto pr-1">
                        {visible.length === 0 ? (
                          <p className="px-2 py-2 text-xs text-slate-400">
                            {q
                              ? "No matching companies."
                              : "Type above to search any company in India."}
                          </p>
                        ) : (
                          visible.map((item) => (
                            <label
                              key={item.slug}
                              className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-sm text-slate-700 transition hover:bg-slate-50"
                            >
                              <input
                                type="checkbox"
                                checked={selectedCompanies.includes(item.name)}
                                onChange={() =>
                                  toggleValue(
                                    selectedCompanies,
                                    item.name,
                                    setSelectedCompanies
                                  )
                                }
                                className="h-4 w-4 shrink-0 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                              />
                              <span className="min-w-0 flex-1 truncate font-medium">
                                {item.name}
                              </span>
                              {(item.verified_referrers_count ?? 0) > 0 && (
                                <span
                                  title={`${item.verified_referrers_count} verified referrer(s) active`}
                                  className="h-2 w-2 shrink-0 rounded-full bg-emerald-500"
                                />
                              )}
                            </label>
                          ))
                        )}
                      </div>
                    </div>
                  );
                })()}
              </div>
            </CollapsibleSection>

            <CollapsibleSection title="Role Category">
              <div className="max-h-52 space-y-1 overflow-y-auto pr-1">
                {(facets?.roles ?? []).map((item) => (
                  <label
                    key={item.role}
                    className="flex cursor-pointer items-center justify-between rounded-lg px-2 py-1 text-sm transition hover:bg-slate-50"
                  >
                    <span className="flex items-center gap-2 text-slate-700">
                      <input
                        type="checkbox"
                        checked={selectedRoles.includes(item.role)}
                        onChange={() =>
                          toggleValue(selectedRoles, item.role, setSelectedRoles)
                        }
                        className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                      />
                      <span className="truncate text-xs font-medium">
                        {item.role}
                      </span>
                    </span>
                    <span className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-500 tabular-nums">
                      {item.count}
                    </span>
                  </label>
                ))}
              </div>
            </CollapsibleSection>

            <CollapsibleSection title="India City">
              <div className="space-y-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={cityFilterQuery}
                    onChange={(e) => setCityFilterQuery(e.target.value)}
                    placeholder="Filter cities..."
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pr-7 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                  {cityFilterQuery && (
                    <button
                      type="button"
                      aria-label="Clear city filter"
                      onClick={() => setCityFilterQuery("")}
                      className="absolute top-1/2 right-2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </div>

                {(() => {
                  const cq = cityFilterQuery.trim().toLowerCase();
                  const visibleCities = (facets?.locations ?? []).filter((item) =>
                    !cq || item.city.toLowerCase().includes(cq)
                  );
                  return (
                    <div className="max-h-48 space-y-1 overflow-y-auto pr-1">
                      {visibleCities.length === 0 ? (
                        <p className="px-2 py-2 text-xs text-slate-400">
                          No matching cities.
                        </p>
                      ) : (
                        visibleCities.map((item) => (
                          <label
                            key={item.city}
                            className="flex cursor-pointer items-center justify-between rounded-lg px-2 py-1 text-sm transition hover:bg-slate-50"
                          >
                            <span className="flex items-center gap-2 text-slate-700">
                              <input
                                type="checkbox"
                                checked={selectedLocations.includes(item.city)}
                                onChange={() =>
                                  toggleValue(
                                    selectedLocations,
                                    item.city,
                                    setSelectedLocations
                                  )
                                }
                                className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                              />
                              <span className="text-xs font-medium">{item.city}</span>
                            </span>
                            <span className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-500 tabular-nums">
                              {item.count}
                            </span>
                          </label>
                        ))
                      )}
                    </div>
                  );
                })()}
              </div>
            </CollapsibleSection>

            <CollapsibleSection title="Workplace Mode" defaultOpen={false}>
              <div className="space-y-1">
                {(facets?.workplace_types ?? []).map((item) => (
                  <label
                    key={item.type}
                    className="flex cursor-pointer items-center justify-between rounded-lg px-2 py-1 text-sm hover:bg-slate-50"
                  >
                    <span className="flex items-center gap-2 text-slate-700">
                      <input
                        type="checkbox"
                        checked={selectedWorkplaces.includes(item.type)}
                        onChange={() =>
                          toggleValue(
                            selectedWorkplaces,
                            item.type,
                            setSelectedWorkplaces
                          )
                        }
                        className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                      />
                      <span className="text-xs font-medium">{item.type}</span>
                    </span>
                    <span className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-500 tabular-nums">
                      {item.count}
                    </span>
                  </label>
                ))}
              </div>
            </CollapsibleSection>

            {(facets?.top_skills.length ?? 0) > 0 && (
              <CollapsibleSection title="Top Skills" defaultOpen={false}>
                <div className="flex flex-wrap gap-1.5">
                  {facets!.top_skills.slice(0, 14).map((item) => {
                    const active = selectedSkills.includes(item.skill);
                    return (
                      <button
                        key={item.skill}
                        type="button"
                        onClick={() =>
                          toggleValue(selectedSkills, item.skill, setSelectedSkills)
                        }
                        className={`rounded-md border px-2 py-0.5 text-xs font-medium transition ${
                          active
                            ? "border-indigo-600 bg-indigo-600 text-white"
                            : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                        }`}
                      >
                        {item.skill}{" "}
                        <span className="font-mono text-[10px] opacity-75 tabular-nums">
                          {item.count}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </CollapsibleSection>
            )}
          </Card>
            <div className="mt-4 lg:hidden">
              <button
                type="button"
                onClick={() => setMobileFiltersOpen(false)}
                className="w-full rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white shadow-xs hover:bg-indigo-700"
              >
                Show {(jobsData?.total ?? 0).toLocaleString()} Matching Roles
              </button>
            </div>
          </div>
        </aside>

        {/* Main Job Cards */}
        <section className="space-y-3.5 lg:col-span-9">
          {useWalletReapply && (user?.wallet_credits_inr ?? 0) > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-950">
              <span className="font-semibold">
                ReferHub Wallet Credits Ready:{" "}
                <span className="font-mono font-bold tabular-nums">
                  ₹{user?.wallet_credits_inr ?? 0}
                </span>{" "}
                available — click &ldquo;Request Referral&rdquo; on any matching role for instant 1-click checkout.
              </span>
            </div>
          )}
          {loadingJobs ? (
            <SkeletonCard rows={5} />
          ) : totalDbJobsEmpty ? (
            <EmptyState
              title="No jobs synced to PostgreSQL yet"
              description="Run an ingestion sync from the Admin Sync Console to populate live India openings across all 5 Tier-1 companies."
              action={
                user?.is_admin === true ? (
                  <button
                    type="button"
                    onClick={() => onNavigate("/admin/ingest")}
                    className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
                  >
                    Go to Admin Sync Console
                  </button>
                ) : undefined
              }
            />
          ) : !jobsData || jobsData.items.length === 0 ? (
            <EmptyState
              title="No roles match your filters"
              description="Can't find your role? Paste the official Job ID & URL to request a referral directly."
              action={
                <div className="flex flex-wrap items-center justify-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => setCustomJobModalOpen(true)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
                  >
                    <Link2 className="h-4 w-4" />
                    Paste Job ID &amp; URL
                  </button>
                  <button
                    type="button"
                    onClick={clearAllFilters}
                    className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Clear all filters
                  </button>
                </div>
              }
            />
          ) : (
            <>
              <div className="space-y-3.5">
                {jobsData.items.map((job: JobCardOut) => {
                  const extraSkills = Math.max(0, job.skills.length - 4);
                  return (
                    <Card
                      key={job.id}
                      interactive
                      padding="md"
                      className="cursor-pointer"
                      onClick={() => openJobDetail(job.id)}
                    >
                      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 flex-1 space-y-2.5">
                          {/* Top row: Company monogram + active referrers + relative date */}
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2.5">
                              <CompanyLogo companyName={job.company_name} size="md" />
                              <span className="text-xs font-bold text-slate-900">
                                {job.company_name}
                              </span>
                              {job.verified_referrers_count > 0 ? (
                                <Badge variant="emerald" className="py-0.5 text-[11px]">
                                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
                                  Verified Referrers Active • 24h SLA
                                </Badge>
                              ) : (
                                <Badge variant="amber" className="py-0.5 text-[11px]">
                                  Unlock Company
                                </Badge>
                              )}
                            </div>

                            <span className="font-mono text-[11px] font-medium text-slate-400 tabular-nums">
                              {formatRelativeDate(job.posted_at)}
                            </span>
                          </div>

                          {/* Title */}
                          <h2 className="font-heading text-base font-bold tracking-tight text-slate-950 sm:text-lg">
                            <button
                              type="button"
                              onClick={() => openJobDetail(job.id)}
                              className="text-left transition hover:text-indigo-700"
                            >
                              {job.title}
                            </button>
                          </h2>

                          {/* Clean Metadata Pill Row */}
                          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
                            <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 font-medium">
                              <MapPin className="h-3 w-3 text-slate-400" />
                              {job.locations.slice(0, 2).join(", ")}
                              {job.locations.length > 2 && ` +${job.locations.length - 2}`}
                            </span>
                            {job.workplace_type &&
                              job.workplace_type.toLowerCase() !== "not specified" && (
                                <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium">
                                  {job.workplace_type}
                                </span>
                              )}
                            {job.experience_label && (
                              <span className="inline-flex items-center gap-1 rounded-md bg-amber-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-800 tabular-nums">
                                <Clock className="h-3 w-3" />
                                {job.experience_label}
                              </span>
                            )}
                            <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                              {job.normalized_role}
                            </span>
                            {job.seniority_level && job.seniority_level !== "Unspecified" && (
                              <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                                {job.seniority_level}
                              </span>
                            )}
                            {typeof job.match_score === "number" && (
                              <Badge variant="emerald" className="font-mono text-[11px] font-bold tabular-nums">
                                {job.match_score}% Match
                              </Badge>
                            )}
                          </div>

                          {/* Max 4 skill tags + "+N more" */}
                          {job.skills.length > 0 && (
                            <div className="flex flex-wrap gap-1.5 pt-0.5">
                              {job.skills.slice(0, 4).map((skill) => (
                                <span
                                  key={skill}
                                  className="rounded-md border border-slate-200/80 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700"
                                >
                                  {skill}
                                </span>
                              ))}
                              {extraSkills > 0 && (
                                <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-500">
                                  +{extraSkills} more
                                </span>
                              )}
                            </div>
                          )}
                        </div>

                        {/* Actions */}
                        <div
                          className="flex shrink-0 flex-row items-center gap-2 sm:flex-col sm:items-end"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {job.verified_referrers_count === 0 ? (
                            <button
                              type="button"
                              onClick={() => openJobDetail(job.id)}
                              className="inline-flex items-center gap-1.5 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-900 shadow-2xs transition hover:bg-amber-100"
                            >
                              <Users className="h-3.5 w-3.5 text-amber-700" />
                              Unlock Referrals
                            </button>
                          ) : (
                            <button
                              type="button"
                              onClick={() => onNavigate(buildCheckoutUrl(job))}
                              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
                            >
                              <UserPlus className="h-3.5 w-3.5" />
                              Request Referral
                            </button>
                          )}

                          <button
                            type="button"
                            onClick={() => {
                              if (!user) {
                                onNavigate("/login");
                                return;
                              }
                              if (!isPro) {
                                setProModalOpen(true);
                                return;
                              }
                              onNavigate(`/jobs/${job.id}/tailor-resume`);
                            }}
                            title={
                              isPro
                                ? "Edit & tailor your resume for this specific job before requesting a referral"
                                : "Upgrade to ReferHub Pro (₹49/mo) to tailor your resume for this job"
                            }
                            className={`inline-flex items-center gap-1 rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                              isPro
                                ? "border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
                                : "border-slate-200 bg-slate-50 text-slate-500 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
                            }`}
                          >
                            {isPro ? (
                              <Sparkles className="h-3.5 w-3.5" />
                            ) : (
                              <Lock className="h-3.5 w-3.5" />
                            )}
                            Tailor Resume
                            {!isPro && (
                              <span className="rounded bg-indigo-100 px-1 py-0.5 text-[10px] font-bold text-indigo-700">
                                Pro
                              </span>
                            )}
                          </button>

                          <button
                            type="button"
                            onClick={() => openJobDetail(job.id, "details")}
                            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
                          >
                            Details
                          </button>

                          <button
                            type="button"
                            onClick={() => openJobDetail(job.id, "insights")}
                            className="inline-flex items-center gap-1 rounded-xl border border-indigo-200 bg-indigo-50/70 px-3 py-1.5 text-[11px] font-semibold text-indigo-700 transition hover:bg-indigo-100"
                          >
                            <MessageSquareText className="h-3 w-3" />
                            Interview &amp; CTC Insights ({job.insights_count ?? 0})
                          </button>
                        </div>
                      </div>
                    </Card>
                  );
                })}
              </div>

              {/* Pagination */}
              {jobsData.total_pages > 1 && (
                <Card
                  padding="sm"
                  className="flex flex-col items-center justify-between gap-3 text-xs text-slate-600 sm:flex-row"
                >
                  <div className="tabular-nums">
                    Showing{" "}
                    <span className="font-semibold text-slate-900">
                      {((jobsData.page - 1) * jobsData.page_size + 1).toLocaleString()}
                    </span>
                    –
                    <span className="font-semibold text-slate-900">
                      {Math.min(
                        jobsData.page * jobsData.page_size,
                        jobsData.total
                      ).toLocaleString()}
                    </span>{" "}
                    of{" "}
                    <span className="font-semibold text-slate-900">
                      {jobsData.total.toLocaleString()}
                    </span>{" "}
                    roles
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      disabled={jobsData.page <= 1}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                    >
                      <ChevronLeft className="h-3.5 w-3.5" />
                      Prev
                    </button>
                    <span className="font-mono text-xs font-semibold text-slate-700 tabular-nums">
                      {jobsData.page} / {jobsData.total_pages}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setPage((p) => Math.min(jobsData.total_pages, p + 1))
                      }
                      disabled={jobsData.page >= jobsData.total_pages}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                    >
                      Next
                      <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </Card>
              )}
            </>
          )}
        </section>
      </div>

      {/* Slide-over Job Details Drawer */}
      <Modal
        open={Boolean(detailJob || loadingDetail)}
        onClose={() => !loadingDetail && setDetailJob(null)}
        variant="drawer"
        title={detailJob?.title ?? "Loading Role Details..."}
        subtitle={
          detailJob
            ? `${detailJob.company_name} • ${detailJob.normalized_role}`
            : undefined
        }
      >
        {loadingDetail ? (
          <div className="flex items-center justify-center py-16 text-slate-500">
            <Loader2 className="mr-2 h-5 w-5 animate-spin text-indigo-600" />
            Loading role details...
          </div>
        ) : detailJob ? (
          <div className="space-y-5">
            {/* Header matching Referral Checkout layout */}
            <div className="flex flex-col gap-3.5 rounded-2xl border border-slate-200 bg-white p-4 sm:flex-row sm:items-start">
              <CompanyLogo
                companyName={detailJob.company_name}
                logoUrl={detailJob.company_logo_url}
                size="lg"
              />
              <div className="min-w-0 flex-1 space-y-2">
                <div className="text-xs font-bold tracking-wider text-indigo-600 uppercase">
                  {detailJob.company_name}
                </div>
                <h2 className="font-heading text-lg leading-snug font-extrabold text-slate-950">
                  {detailJob.title}
                </h2>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-slate-500">
                  <span className="font-medium text-slate-700">
                    {detailJob.company_name} · Job ID:{" "}
                    <span className="font-mono">{detailJob.external_job_id}</span>
                    {detailJob.posted_at
                      ? ` · ${new Date(detailJob.posted_at).toLocaleDateString("en-US", {
                          month: "short",
                          day: "numeric",
                          year: "numeric",
                        })}`
                      : ""}
                  </span>
                  <span className="inline-flex items-center gap-1 text-slate-600">
                    <MapPin className="h-3.5 w-3.5 text-slate-400" />
                    {detailJob.locations.join(", ")}
                  </span>
                  <a
                    href={detailJob.apply_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-semibold text-indigo-600 hover:text-indigo-800 hover:underline"
                  >
                    Review original
                    <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {detailJob.verified_referrers_count > 0 ? (
                    <Badge variant="emerald">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                      Referral available
                    </Badge>
                  ) : (
                    <Badge variant="amber">
                      <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                      Waitlist / Unlock company
                    </Badge>
                  )}
                  {detailJob.workplace_type &&
                    detailJob.workplace_type.toLowerCase() !== "not specified" && (
                      <Badge variant="neutral">{detailJob.workplace_type}</Badge>
                    )}
                  <Badge variant="neutral">
                    <Briefcase className="h-3 w-3" />
                    {detailJob.employment_type ?? "Full-time"}
                  </Badge>
                  {detailJob.experience_label && (
                    <Badge variant="amber" className="font-mono tabular-nums">
                      {detailJob.experience_label}
                    </Badge>
                  )}
                </div>
              </div>
            </div>

            {/* Drawer Mode Tabs */}
            <div className="flex items-center gap-2 border-b border-slate-200 pb-2.5">
              <button
                type="button"
                onClick={() => setDetailTab("details")}
                className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  detailTab === "details"
                    ? "bg-slate-900 text-white"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                Role Overview
              </button>
              <button
                type="button"
                onClick={() => setDetailTab("insights")}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  detailTab === "insights"
                    ? "bg-indigo-600 text-white"
                    : "bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
                }`}
              >
                <MessageSquareText className="h-3.5 w-3.5" />
                Interview &amp; CTC Insights ({detailJob.insights_count ?? 0})
              </button>
            </div>

            {detailTab === "insights" ? (
              <CompanyInsightsPanel
                companyId={detailJob.company_id}
                companyName={detailJob.company_name}
                defaultRoleTitle={detailJob.title}
                defaultLocation={detailJob.locations[0]}
                defaultExperienceYears={detailJob.experience_min_years}
                onRequireLogin={() => {
                  setDetailJob(null);
                  onNavigate("/login");
                }}
                onCountChange={(cnt) =>
                  setDetailJob((prev) =>
                    prev ? { ...prev, insights_count: cnt } : prev
                  )
                }
              />
            ) : (
              <>
            {/* About the role, Responsibilities, Required skills & Qualifications — matching Referral Checkout */}
            <div className="space-y-6 rounded-2xl border border-slate-200 bg-white p-5">
              <div>
                <h3 className="font-heading text-base font-bold text-slate-900">
                  About the role
                </h3>
                {(() => {
                  const stripLinks = (text: string) =>
                    text
                      .replace(/https?:\/\/\S+/gi, "")
                      .replace(/\bwww\.\S+/gi, "")
                      .replace(/\(\s*\)/g, "")
                      .replace(/[ \t]{2,}/g, " ")
                      .trim();
                  const aboutText = stripLinks(
                    (detailJob.about_description ?? detailJob.description ?? "").trim()
                  );
                  const paragraphs = aboutText
                    .split(/\n{2,}/)
                    .map((p) =>
                      p
                        .split("\n")
                        .map((ln) => stripLinks(ln))
                        .filter(Boolean)
                        .join("\n")
                    )
                    .filter(Boolean);
                  const isLong = aboutText.length > 420 || paragraphs.length > 2;
                  if (hydratingDetail && paragraphs.length === 0) {
                    return (
                      <div className="mt-3 animate-pulse space-y-2.5" aria-busy="true">
                        <div className="h-3.5 w-3/4 rounded bg-slate-200" />
                        <div className="h-3.5 w-full rounded bg-slate-200/80" />
                        <div className="h-3.5 w-5/6 rounded bg-slate-200/80" />
                        <div className="h-3.5 w-2/3 rounded bg-slate-200/70" />
                      </div>
                    );
                  }
                  if (paragraphs.length === 0) {
                    return (
                      <div className="mt-3 rounded-2xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-950">
                        <div className="font-bold">
                          Unable to auto-load full description
                        </div>
                        <p className="mt-0.5 text-amber-800">
                          {detailJob.company_name}&apos;s portal temporarily blocked automated reading. Use the Official Posting button below to read the full posting.
                        </p>
                      </div>
                    );
                  }
                  return (
                    <div className="mt-3">
                      <div
                        className={`relative space-y-3.5 text-sm leading-relaxed text-slate-700 ${
                          isLong && !aboutExpanded
                            ? "max-h-52 overflow-hidden"
                            : ""
                        }`}
                      >
                        {paragraphs.map((para, idx) => {
                          const lines = para
                            .split("\n")
                            .map((ln) => ln.trim())
                            .filter(Boolean);
                          const isBulletList =
                            lines.length > 0 &&
                            lines.every((ln) => /^[•\-*]/.test(ln));
                          if (isBulletList) {
                            return (
                              <ul key={idx} className="list-disc space-y-1.5 pl-5">
                                {lines.map((ln, bIdx) => (
                                  <li key={bIdx}>
                                    {ln.replace(/^[•\-*]\s*/, "")}
                                  </li>
                                ))}
                              </ul>
                            );
                          }
                          const hasMixedBullets = lines.some((ln) =>
                            /^[•\-*]/.test(ln)
                          );
                          if (hasMixedBullets) {
                            return (
                              <div key={idx} className="space-y-1.5">
                                {lines.map((ln, lIdx) =>
                                  /^[•\-*]/.test(ln) ? (
                                    <div key={lIdx} className="flex gap-2 pl-2">
                                      <span className="text-slate-400">•</span>
                                      <span>{ln.replace(/^[•\-*]\s*/, "")}</span>
                                    </div>
                                  ) : (
                                    <p key={lIdx} className="font-semibold text-slate-900">
                                      {ln}
                                    </p>
                                  )
                                )}
                              </div>
                            );
                          }
                          return (
                            <p key={idx} className="whitespace-pre-line">
                              {para}
                            </p>
                          );
                        })}
                        {isLong && !aboutExpanded && (
                          <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-white to-transparent" />
                        )}
                      </div>
                      {isLong && (
                        <button
                          type="button"
                          onClick={() => setAboutExpanded((v) => !v)}
                          className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 transition hover:text-indigo-800"
                        >
                          {aboutExpanded ? (
                            <>
                              Show less
                              <ChevronUp className="h-3.5 w-3.5" />
                            </>
                          ) : (
                            <>
                              Read more
                              <ChevronDown className="h-3.5 w-3.5" />
                            </>
                          )}
                        </button>
                      )}
                    </div>
                  );
                })()}
              </div>

              {detailJob.skills.length > 0 && (
                <div className="border-t border-slate-100 pt-5">
                  <h3 className="font-heading text-base font-bold text-slate-900">
                    Required skills
                  </h3>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {detailJob.skills.map((skill) => (
                      <span
                        key={skill}
                        className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-semibold text-slate-700"
                      >
                        {skill}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {(detailJob.qualifications?.length ?? 0) > 0 && (
                <div className="border-t border-slate-100 pt-5">
                  <h3 className="font-heading text-base font-bold text-slate-900">
                    Qualifications
                  </h3>
                  <ul className="mt-3 list-disc space-y-2 pl-5 text-sm leading-relaxed text-slate-700">
                    {detailJob.qualifications!.map((item, idx) => (
                      <li key={idx}>
                        {item
                          .replace(/https?:\/\/\S+/gi, "")
                          .replace(/\bwww\.\S+/gi, "")
                          .replace(/\(\s*\)/g, "")
                          .replace(/[ \t]{2,}/g, " ")
                          .trim()}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            {detailJob.verified_referrers_count === 0 ? (
              <div className="space-y-3 rounded-2xl border border-amber-200 bg-gradient-to-br from-amber-50 to-indigo-50/50 p-4 text-xs text-slate-800">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-heading text-sm font-bold text-slate-950">
                    Unlock Referrals at {detailJob.company_name}
                  </div>
                  <Badge variant="amber" className="font-mono tabular-nums">
                    <Users className="h-3 w-3" />
                    {detailDemand?.demand_count ?? 0}{" "}
                    {(detailDemand?.demand_count ?? 0) === 1
                      ? "candidate waiting"
                      : "candidates waiting"}
                  </Badge>
                </div>
                <p className="text-slate-600">
                  No verified {detailJob.company_name} referrer is active yet. Join the priority waitlist to get alerted the moment an employee verifies — or invite a friend at {detailJob.company_name} (they earn ₹399/referral).
                </p>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={requestingUnlock}
                    onClick={() => handleRequestCompanyReferrer(detailJob.company_id)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-amber-700 disabled:opacity-60"
                  >
                    {requestingUnlock ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Bell className="h-3.5 w-3.5" />
                    )}
                    {detailDemand?.already_requested
                      ? "Waitlist Alert Active ✓"
                      : "Notify Me When Live"}
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      const shareUrl = fullInviteUrl(
                        detailDemand?.invite_url,
                        detailJob.company_slug
                      );
                      navigator.clipboard.writeText(shareUrl);
                      pushToast({
                        type: "success",
                        title: "Invite Link Copied",
                        description: `Share with a ${detailJob.company_name} employee to unlock referrals.`,
                      });
                    }}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-white px-3 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-50"
                  >
                    <Copy className="h-3.5 w-3.5" />
                    Copy Invite Link
                  </button>

                  <a
                    href={`https://wa.me/?text=${encodeURIComponent(
                      `Hey! Candidates on ReferHub are waiting for referrals at ${detailJob.company_name}. Verify your work email & earn ₹399/referral: ${fullInviteUrl(
                        detailDemand?.invite_url,
                        detailJob.company_slug
                      )}`
                    )}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-700 hover:bg-emerald-100"
                  >
                    <Share2 className="h-3.5 w-3.5" />
                    Share on WhatsApp
                  </a>
                </div>
              </div>
            ) : (
              <div className="rounded-2xl border border-indigo-200 bg-indigo-50/60 p-4 text-xs text-indigo-950">
                <div className="flex items-center gap-1.5 font-bold">
                  <Sparkles className="h-4 w-4 text-indigo-600" />
                  24-Hour SLA Escrow Protection
                </div>
                <p className="mt-1 text-indigo-800/80">
                  Requesting a referral holds your fee safely in escrow and
                  notifies verified {detailJob.company_name} employees
                  immediately. Auto-refunded if unfulfilled in 24 hours.
                </p>
              </div>
            )}

            <div className="flex flex-col gap-2.5 border-t border-slate-100 pt-4 sm:flex-row">
              {detailJob.verified_referrers_count === 0 ? (
                <button
                  type="button"
                  disabled={requestingUnlock}
                  onClick={() => handleRequestCompanyReferrer(detailJob.company_id)}
                  className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-amber-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-amber-700 disabled:opacity-60"
                >
                  <Bell className="h-4 w-4" />
                  {detailDemand?.already_requested
                    ? "Notify Me & Share Invite Link"
                    : "Notify Me & Invite a Referrer"}
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    const target = buildCheckoutUrl(detailJob);
                    setDetailJob(null);
                    onNavigate(target);
                  }}
                  className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
                >
                  <UserPlus className="h-4 w-4" />
                  Request Referral
                </button>
              )}

              <button
                type="button"
                onClick={() => {
                  if (!user) {
                    setDetailJob(null);
                    onNavigate("/login");
                    return;
                  }
                  if (!isPro) {
                    setProModalOpen(true);
                    return;
                  }
                  const targetId = detailJob.id;
                  setDetailJob(null);
                  onNavigate(`/jobs/${targetId}/tailor-resume`);
                }}
                className={`inline-flex items-center justify-center gap-1.5 rounded-xl border px-4 py-2.5 text-sm font-semibold transition ${
                  isPro
                    ? "border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
                    : "border-slate-200 bg-slate-50 text-slate-500 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
                }`}
              >
                {isPro ? (
                  <Sparkles className="h-4 w-4" />
                ) : (
                  <Lock className="h-4 w-4" />
                )}
                Tailor Resume
              </button>

              <a
                href={detailJob.apply_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Official Posting
                <ArrowUpRight className="h-4 w-4" />
              </a>
            </div>
              </>
            )}
          </div>
        ) : null}
      </Modal>

      {/* Request Referral & Match Score + Escrow Modal */}
      {referralModalJobId && (
        <RequestReferralModal
          jobId={referralModalJobId}
          onClose={() => setReferralModalJobId(null)}
          onSuccessNavigate={() => {
            setReferralModalJobId(null);
            onNavigate("/my-referrals");
          }}
          onGoToProfile={() => {
            setReferralModalJobId(null);
            onNavigate("/profile");
          }}
        />
      )}

      {/* Custom Specific Job Link Modal */}
      {customJobModalOpen && (
        <CustomJobRequestModal
          initialCompanyName={
            selectedCompanies.length === 1 ? selectedCompanies[0] : undefined
          }
          onClose={() => setCustomJobModalOpen(false)}
          onSuccessNavigate={() => {
            setCustomJobModalOpen(false);
            onNavigate("/my-referrals");
          }}
          onGoToProfile={() => {
            setCustomJobModalOpen(false);
            onNavigate("/profile");
          }}
          onGoToLogin={() => {
            setCustomJobModalOpen(false);
            onNavigate("/login");
          }}
        />
      )}
      <ProUpgradeModal
        open={proModalOpen}
        onClose={() => setProModalOpen(false)}
        onUpgraded={() => {
          setIsPro(true);
          setShortlistOnly(true);
        }}
      />
    </div>
  );
}
