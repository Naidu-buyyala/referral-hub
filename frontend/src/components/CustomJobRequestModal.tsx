import { useEffect, useMemo, useState, type FormEvent } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  ChevronDown,
  Link2,
  Loader2,
  MapPin,
  Search,
  Sparkles,
  UserPlus,
  Wand2,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { apiUrl } from "../services/apiBase";
import type {
  InspectUrlResponse,
  MatchPreviewOut,
  SupportedCompanyOut,
} from "../types/job";
import RequestReferralModal from "./RequestReferralModal";
import { Badge, CompanyLogo, Modal, useToast } from "./ui";

interface CustomJobRequestModalProps {
  initialCompanyName?: string;
  onClose: () => void;
  onSuccessNavigate: () => void;
  onGoToProfile: () => void;
  onGoToLogin: () => void;
}

const INDIA_LOCATIONS = [
  "Bengaluru",
  "Hyderabad",
  "Pune",
  "Chennai",
  "Gurugram",
  "Noida",
  "Mumbai",
  "Remote India",
];

export default function CustomJobRequestModal({
  initialCompanyName,
  onClose,
  onSuccessNavigate,
  onGoToProfile,
  onGoToLogin,
}: CustomJobRequestModalProps) {
  const { user, authFetch } = useAuth();
  const { pushToast } = useToast();

  const [companies, setCompanies] = useState<SupportedCompanyOut[]>([]);
  const [loadingCompanies, setLoadingCompanies] = useState(true);
  const [companyDropdownOpen, setCompanyDropdownOpen] = useState(false);
  const [companySearch, setCompanySearch] = useState("");
  const [selectedSlug, setSelectedSlug] = useState("");
  const [selectedCompanyObj, setSelectedCompanyObj] = useState<SupportedCompanyOut | null>(null);
  const [customCompanyName, setCustomCompanyName] = useState("");

  const [externalJobId, setExternalJobId] = useState("");
  const [applyUrl, setApplyUrl] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [location, setLocation] = useState("Bengaluru");

  const [inspectingUrl, setInspectingUrl] = useState(false);
  const [inspectHint, setInspectHint] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [customPreview, setCustomPreview] = useState<MatchPreviewOut | null>(null);

  const profilePct = user?.candidate_profile?.completion_percentage ?? 0;
  const meetsProfileGate = Boolean(user?.candidate_profile?.meets_referral_gate);

  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      const q = companySearch.trim();
      const qs = new URLSearchParams({ limit: "50", include_domains: "true" });
      if (q) qs.set("search", q);
      fetch(apiUrl(`/api/v1/companies?${qs.toString()}`))
        .then((res) => (res.ok ? res.json() : null))
        .then((data: SupportedCompanyOut[] | null) => {
          if (active && Array.isArray(data)) {
            setCompanies(data);
            if (!q && initialCompanyName) {
              const match = data.find(
                (c) =>
                  c.name.toLowerCase() === initialCompanyName.toLowerCase() ||
                  c.slug.toLowerCase() === initialCompanyName.toLowerCase()
              );
              if (match) {
                setSelectedSlug(match.slug);
                setSelectedCompanyObj(match);
              }
            }
          }
        })
        .catch(() => {})
        .finally(() => {
          if (active) setLoadingCompanies(false);
        });
    }, companySearch.trim() ? 300 : 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [companySearch]); // eslint-disable-line react-hooks/exhaustive-deps

  const selectedCompany = useMemo(
    () =>
      selectedSlug === "__other__" || !selectedSlug
        ? null
        : selectedCompanyObj && selectedCompanyObj.slug === selectedSlug
          ? selectedCompanyObj
          : companies.find((c) => c.slug === selectedSlug) ?? null,
    [companies, selectedSlug, selectedCompanyObj]
  );

  const filteredCompanies = useMemo(() => {
    const q = companySearch.trim().toLowerCase();
    if (!q) return companies;
    return companies.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.slug.toLowerCase().includes(q) ||
        c.allowed_email_domains.some((d) => d.toLowerCase().includes(q))
    );
  }, [companies, companySearch]);

  // Step 2: Transition seamlessly into existing Match Score + Escrow Checkout modal
  if (customPreview) {
    return (
      <RequestReferralModal
        jobId={customPreview.job_id}
        initialPreview={customPreview}
        onClose={onClose}
        onSuccessNavigate={onSuccessNavigate}
        onGoToProfile={onGoToProfile}
      />
    );
  }

  async function handleInspectUrl() {
    if (!applyUrl.trim()) {
      setErrorMsg("Paste the official career portal URL first.");
      return;
    }
    setInspectingUrl(true);
    setErrorMsg(null);
    setInspectHint(null);
    try {
      const res = await authFetch("/api/v1/jobs/inspect-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          apply_url: applyUrl.trim(),
          company_slug:
            selectedSlug === "__other__" || !selectedSlug ? undefined : selectedSlug,
          company_name:
            selectedSlug === "__other__"
              ? customCompanyName.trim() || undefined
              : selectedCompany?.name,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Could not inspect URL");
      }
      const typed = data as InspectUrlResponse;
      if (typed.suggested_title && !jobTitle.trim()) {
        setJobTitle(typed.suggested_title);
      } else if (typed.suggested_title) {
        setJobTitle(typed.suggested_title);
      }
      if (typed.suggested_location) {
        setLocation(typed.suggested_location);
      }
      if (typed.detected_job_id && !externalJobId.trim()) {
        setExternalJobId(typed.detected_job_id);
      }
      setInspectHint(
        typed.note ||
          (typed.reachable
            ? "Metadata extracted from career page."
            : "Portal blocked preview; enter job title manually.")
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "URL inspection failed");
    } finally {
      setInspectingUrl(false);
    }
  }

  async function handleSubmitPreview(e: FormEvent) {
    e.preventDefault();
    if (!user) {
      onGoToLogin();
      return;
    }
    if (!meetsProfileGate) {
      onGoToProfile();
      return;
    }
    if (!selectedSlug) {
      setErrorMsg("Search and select a Target Company first.");
      setCompanyDropdownOpen(true);
      return;
    }
    if (selectedSlug === "__other__" && customCompanyName.trim().length < 2) {
      setErrorMsg("Enter the unlisted company name (at least 2 characters).");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const payload =
        selectedSlug === "__other__"
          ? {
              company_name: customCompanyName.trim(),
              external_job_id: externalJobId.trim(),
              apply_url: applyUrl.trim(),
              job_title: jobTitle.trim(),
              location: location.trim() || "Bengaluru",
            }
          : {
              company_slug: selectedSlug,
              external_job_id: externalJobId.trim(),
              apply_url: applyUrl.trim(),
              job_title: jobTitle.trim(),
              location: location.trim() || "Bengaluru",
            };
      const res = await authFetch("/api/v1/referrals/custom-job-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Could not validate custom job link");
      }
      const preview = data as MatchPreviewOut;
      pushToast({
        type: "success",
        title: `Matched at ${preview.match_score}%`,
        description: `Ready to broadcast ${preview.company_name} Job #${externalJobId.trim()}.`,
      });
      setCustomPreview(preview);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Submission failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      maxWidthClass="max-w-xl"
      title="Submit Specific Job Link"
      subtitle="Step 1 of 2 • Enter official requisition details from the company portal"
    >
      {!user ? (
        <div className="space-y-4">
          <div className="rounded-2xl border border-indigo-200 bg-indigo-50/70 p-4 text-sm text-indigo-950">
            <p className="font-semibold">Sign in to request a custom job referral</p>
            <p className="mt-1 text-xs text-indigo-800/80">
              Your profile and PDF resume are used to score your fit before
              broadcasting the official job ID to verified employees.
            </p>
          </div>
          <button
            type="button"
            onClick={onGoToLogin}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            <UserPlus className="h-4 w-4" />
            Sign In / Create Account
          </button>
        </div>
      ) : !meetsProfileGate ? (
        <div className="space-y-4">
          <div className="flex items-start gap-2.5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
            <div>
              <p className="font-bold">
                Profile completion is {profilePct}% (80% required)
              </p>
              <p className="mt-1 text-xs text-amber-800">
                Complete your skills, bio pitch, and PDF resume so ReferHub can
                compute your Match Score before requesting a referral.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onGoToProfile}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-amber-600 px-4 py-3 text-sm font-semibold text-white hover:bg-amber-700"
          >
            Complete My Profile ({profilePct}% / 80%)
            <ArrowRight className="h-4 w-4" />
          </button>
        </div>
      ) : (
        <form onSubmit={handleSubmitPreview} className="space-y-4">
          {errorMsg && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-800">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <span>{errorMsg}</span>
            </div>
          )}

          {/* Company Searchable Dropdown */}
          <div className="relative">
            <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
              Target Company
            </label>
            <button
              type="button"
              onClick={() => setCompanyDropdownOpen((v) => !v)}
              className="mt-1.5 flex w-full items-center justify-between rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-left text-sm transition hover:border-slate-300 focus:border-indigo-500 focus:bg-white focus:outline-none"
            >
              {selectedSlug === "__other__" ? (
                <span className="flex min-w-0 items-center gap-2.5">
                  <CompanyLogo companyName={customCompanyName.trim() || "Other"} size="sm" />
                  <span className="truncate font-semibold text-slate-900">
                    {customCompanyName.trim() || "Other (Enter Unlisted Company)"}
                  </span>
                </span>
              ) : selectedCompany ? (
                <span className="flex min-w-0 items-center gap-2.5">
                  <CompanyLogo
                    companyName={selectedCompany.name}
                    logoUrl={selectedCompany.logo_url}
                    brandColor={selectedCompany.brand_color}
                    size="sm"
                  />
                  <span className="truncate font-semibold text-slate-900">
                    {selectedCompany.name}
                  </span>
                  {(selectedCompany.verified_referrers_count ?? 0) > 0 ? (
                    <Badge variant="emerald" className="py-0 text-[10px]">
                      {selectedCompany.verified_referrers_count} verified referrer
                      {selectedCompany.verified_referrers_count === 1 ? "" : "s"}
                    </Badge>
                  ) : (
                    <Badge variant="neutral" className="py-0 text-[10px]">
                      0 referrers online yet
                    </Badge>
                  )}
                </span>
              ) : (
                <span className="flex items-center gap-2 text-slate-400">
                  <Search className="h-3.5 w-3.5 shrink-0" />
                  {loadingCompanies ? "Loading companies..." : "Search and select a company..."}
                </span>
              )}
              <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
            </button>

            {companyDropdownOpen && (
              <div className="absolute z-30 mt-1.5 w-full rounded-2xl border border-slate-200 bg-white p-2 shadow-xl">
                <div className="relative mb-2">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={companySearch}
                    onChange={(e) => setCompanySearch(e.target.value)}
                    placeholder="Search companies in India..."
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
                    autoFocus
                  />
                </div>
                <div className="max-h-56 space-y-0.5 overflow-y-auto pr-1">
                  {filteredCompanies.map((c) => {
                    const active = c.slug === selectedSlug;
                    const refCnt = c.verified_referrers_count ?? 0;
                    return (
                      <button
                        key={c.slug}
                        type="button"
                        onClick={() => {
                          setSelectedSlug(c.slug);
                          setSelectedCompanyObj(c);
                          setCompanyDropdownOpen(false);
                          setCompanySearch("");
                        }}
                        className={`flex w-full items-center justify-between rounded-xl px-2.5 py-2 text-left text-xs transition ${
                          active
                            ? "bg-indigo-50 text-indigo-950"
                            : "text-slate-700 hover:bg-slate-50"
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-2.5">
                          <CompanyLogo
                            companyName={c.name}
                            logoUrl={c.logo_url}
                            brandColor={c.brand_color}
                            size="sm"
                          />
                          <span className="truncate font-semibold">{c.name}</span>
                        </span>
                        <span className="flex shrink-0 items-center gap-2">
                          <span
                            className={`rounded-md px-1.5 py-0.5 font-mono text-[10px] ${
                              refCnt > 0
                                ? "bg-emerald-50 font-semibold text-emerald-700"
                                : "bg-slate-100 text-slate-400"
                            }`}
                          >
                            {refCnt} ref
                          </span>
                          {active && <Check className="h-3.5 w-3.5 text-indigo-600" />}
                        </span>
                      </button>
                    );
                  })}
                  {filteredCompanies.length === 0 && (
                    <p className="py-2 text-center text-xs text-slate-400">
                      No matching registered company.
                    </p>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      if (companySearch.trim()) {
                        setCustomCompanyName(companySearch.trim());
                      }
                      setSelectedSlug("__other__");
                      setSelectedCompanyObj(null);
                      setCompanyDropdownOpen(false);
                      setCompanySearch("");
                    }}
                    className="mt-1 flex w-full items-center justify-between rounded-xl border border-dashed border-indigo-200 bg-indigo-50/50 px-2.5 py-2 text-left text-xs font-semibold text-indigo-700 hover:bg-indigo-50"
                  >
                    <span>
                      {companySearch.trim()
                        ? `+ Use unlisted company "${companySearch.trim()}"`
                        : "+ Other (Enter unlisted company name)"}
                    </span>
                  </button>
                </div>
              </div>
            )}

            {selectedSlug === "__other__" && (
              <div className="mt-2">
                <input
                  type="text"
                  required
                  value={customCompanyName}
                  onChange={(e) => setCustomCompanyName(e.target.value)}
                  placeholder="Enter exact company name (e.g., Zepto, Postman, BrowserStack)"
                  className="w-full rounded-xl border border-indigo-200 bg-indigo-50/40 px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>
            )}
          </div>

          {/* Career Portal URL + Auto-Fill */}
          <div>
            <div className="flex items-center justify-between gap-2">
              <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                Direct Career Portal URL
              </label>
              <button
                type="button"
                disabled={inspectingUrl || !applyUrl.trim()}
                onClick={handleInspectUrl}
                className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 transition hover:bg-indigo-100 disabled:opacity-50"
              >
                {inspectingUrl ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <Wand2 className="h-3 w-3" />
                )}
                Auto-Fill Title from URL
              </button>
            </div>
            <div className="relative mt-1.5">
              <Link2 className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="url"
                required
                value={applyUrl}
                onChange={(e) => setApplyUrl(e.target.value)}
                placeholder={
                  selectedCompany?.career_portal_url
                    ? `${selectedCompany.career_portal_url}`
                    : "https://careers.company.com/jobs/..."
                }
                className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pr-3.5 pl-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>
            {inspectHint && (
              <p className="mt-1.5 flex items-center gap-1 text-[11px] text-indigo-700">
                <Sparkles className="h-3 w-3 shrink-0" />
                {inspectHint}
              </p>
            )}
          </div>

          {/* Job / Requisition ID */}
          <div>
            <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
              Official Job / Requisition ID
            </label>
            <input
              type="text"
              required
              minLength={2}
              maxLength={128}
              value={externalJobId}
              onChange={(e) => setExternalJobId(e.target.value)}
              placeholder="e.g. R-194820 or 2754109"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 font-mono text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
            <p className="mt-1 text-[11px] text-slate-500">
              Copy the official Job ID from the company&apos;s career page so the
              referrer can locate it quickly.
            </p>
          </div>

          {/* Job Title + Location */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="sm:col-span-2">
              <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                Job Title
              </label>
              <input
                type="text"
                required
                minLength={2}
                maxLength={300}
                value={jobTitle}
                onChange={(e) => setJobTitle(e.target.value)}
                placeholder="e.g. Senior Software Engineer, Backend"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                India Location
              </label>
              <div className="relative mt-1.5">
                <MapPin className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  required
                  list="referhub-india-cities"
                  value={location}
                  onChange={(e) => setLocation(e.target.value)}
                  placeholder="Bengaluru"
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pr-3 pl-8 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
                <datalist id="referhub-india-cities">
                  {INDIA_LOCATIONS.map((city) => (
                    <option key={city} value={city} />
                  ))}
                </datalist>
              </div>
            </div>
          </div>

          <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Scoring Match...
                </>
              ) : (
                <>
                  Check Match Score &amp; Continue
                  <ArrowRight className="h-4 w-4" />
                </>
              )}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
