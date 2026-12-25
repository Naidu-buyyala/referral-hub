import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  BadgeCheck,
  Building2,
  CheckCircle2,
  Clock,
  KeyRound,
  Loader2,
  Plus,
  Search,
  Send,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  Badge,
  Card,
  CompanyLogo,
  EmptyState,
  SkeletonCard,
  useToast,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { apiUrl } from "../services/apiBase";
import type {
  AdminApproveResponse,
  ReferrerVerificationOut,
  SendOtpResponse,
  SupportedCompanyOut,
} from "../types/job";

interface ReferrerVerifyPageProps {
  onNavigateToLogin: () => void;
}

export default function ReferrerVerifyPage({
  onNavigateToLogin,
}: ReferrerVerifyPageProps) {
  const { user, loading: authLoading, authFetch, refreshUser } = useAuth();
  const { pushToast } = useToast();

  const [verification, setVerification] = useState<ReferrerVerificationOut | null>(
    null
  );
  const [companies, setCompanies] = useState<SupportedCompanyOut[]>([]);
  const [loadingCompanies, setLoadingCompanies] = useState(true);
  const [companySearch, setCompanySearch] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return (params.get("company") || "").trim();
  });
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [companySlug, setCompanySlug] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return (params.get("company") || "").trim().toLowerCase();
  });
  const [inviteRef] = useState<string | null>(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("ref");
  });
  const [customCompanyName, setCustomCompanyName] = useState("");
  const [customCareersUrl, setCustomCareersUrl] = useState("");
  const [workEmail, setWorkEmail] = useState("");
  const [departmentTitle, setDepartmentTitle] = useState("");
  const [tenureYears, setTenureYears] = useState("2");

  const [otpSent, setOtpSent] = useState(false);
  const [devOtpPreview, setDevOtpPreview] = useState<string | null>(null);
  const [otpDigits, setOtpDigits] = useState<string[]>(["", "", "", "", "", ""]);
  const inputRefs = useRef<(HTMLInputElement | null)[]>([]);

  const [sendingOtp, setSendingOtp] = useState(false);
  const [verifyingOtp, setVerifyingOtp] = useState(false);
  const [approving, setApproving] = useState(false);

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
  }, [companySearch]);

  useEffect(() => {
    if (!user) return;
    if (user.referrer_verification) {
      setVerification(user.referrer_verification);
      setCompanySlug(user.referrer_verification.company_slug || "google");
      setWorkEmail(user.referrer_verification.work_email || "");
      setDepartmentTitle(user.referrer_verification.department_or_title || "");
      if (user.referrer_verification.employee_tenure_years !== null) {
        setTenureYears(String(user.referrer_verification.employee_tenure_years));
      }
    }
    let active = true;
    async function loadVerification() {
      const res = await authFetch("/api/v1/referrer/me");
      if (res.ok && active) {
        const data: ReferrerVerificationOut | null = await res.json();
        if (data) {
          setVerification(data);
          setCompanySlug(data.company_slug || "google");
          setWorkEmail(data.work_email || "");
          setDepartmentTitle(data.department_or_title || "");
        }
      }
    }
    loadVerification();
    return () => {
      active = false;
    };
  }, [user?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  if (authLoading) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6 lg:px-8">
        <SkeletonCard rows={2} />
      </div>
    );
  }

  if (!user) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState
          title="Sign in to Verify as a Corporate Referrer"
          description="Verify your official work email via 6-digit OTP to unlock Referrer Studio and earn rewards per verified referral."
          icon={<ShieldCheck className="h-8 w-8" />}
          action={
            <button
              type="button"
              onClick={onNavigateToLogin}
              className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
            >
              Sign In / Quick Demo
            </button>
          }
        />
      </div>
    );
  }

  const isOtherSelected = companySlug === "other";
  const selectedCompany =
    !isOtherSelected && companySlug
      ? companies.find((c) => c.slug === companySlug) ?? null
      : null;
  const domainHint = isOtherSelected
    ? "Official corporate email (Gmail/Yahoo/Outlook rejected)"
    : (selectedCompany?.allowed_email_domains ?? []).length > 0
      ? selectedCompany!.allowed_email_domains.map((d) => `@${d}`).join(" or ")
      : "Select a company first";
  const trimmedSearch = companySearch.trim().toLowerCase();
  const filteredCompanies = trimmedSearch
    ? companies.filter(
        (c) =>
          c.name.toLowerCase().includes(trimmedSearch) ||
          c.slug.toLowerCase().includes(trimmedSearch) ||
          c.allowed_email_domains.some((d) =>
            d.toLowerCase().includes(trimmedSearch)
          )
      )
    : [];
  const otpCode = otpDigits.join("");

  function handleOtpDigitChange(idx: number, raw: string) {
    const clean = raw.replace(/\D/g, "");
    if (!clean) {
      const next = [...otpDigits];
      next[idx] = "";
      setOtpDigits(next);
      return;
    }
    if (clean.length > 1) {
      const chars = clean.slice(0, 6).split("");
      const next = ["", "", "", "", "", ""];
      chars.forEach((ch, i) => {
        next[i] = ch;
      });
      setOtpDigits(next);
      const focusIdx = Math.min(5, chars.length - 1);
      inputRefs.current[focusIdx]?.focus();
      return;
    }
    const next = [...otpDigits];
    next[idx] = clean;
    setOtpDigits(next);
    if (idx < 5) {
      inputRefs.current[idx + 1]?.focus();
    }
  }

  async function handleSendOtp(e: FormEvent) {
    e.preventDefault();
    if (!companySlug) {
      pushToast({
        type: "error",
        title: "Select a Company",
        description: "Type your company name or choose Other to continue.",
      });
      return;
    }
    setSendingOtp(true);
    try {
      const res = await authFetch("/api/v1/referrer/send-otp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          company_slug: companySlug,
          custom_company_name: isOtherSelected ? customCompanyName.trim() : null,
          careers_url: isOtherSelected && customCareersUrl.trim() ? customCareersUrl.trim() : null,
          work_email: workEmail,
          department_or_title: departmentTitle || null,
          employee_tenure_years: tenureYears ? Number(tenureYears) : null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to send OTP");
      }
      const typed = data as SendOtpResponse;
      setVerification(typed.verification);
      if (typed.verification?.company_slug) {
        setCompanySlug(typed.verification.company_slug);
      }
      // Reload supported companies in case a new company was onboarded via "Other"
      fetch(apiUrl("/api/v1/companies?include_domains=true"))
        .then((r) => (r.ok ? r.json() : null))
        .then((list: SupportedCompanyOut[] | null) => {
          if (Array.isArray(list) && list.length > 0) setCompanies(list);
        })
        .catch(() => {});
      setOtpSent(true);
      setDevOtpPreview(typed.dev_otp_preview);
      pushToast({
        type: "success",
        title: "6-Digit OTP Sent",
        description: typed.message,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Corporate Email Rejected",
        description: err instanceof Error ? err.message : "Failed to send OTP",
      });
    } finally {
      setSendingOtp(false);
    }
  }

  async function handleVerifyOtp(e: FormEvent) {
    e.preventDefault();
    setVerifyingOtp(true);
    try {
      const res = await authFetch("/api/v1/referrer/verify-otp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          otp_code: otpCode,
          invite_ref: inviteRef || null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Invalid OTP");
      }
      const updated = data as ReferrerVerificationOut;
      setVerification(updated);
      setOtpSent(false);
      setDevOtpPreview(null);
      setOtpDigits(["", "", "", "", "", ""]);
      await refreshUser();
      pushToast({
        type: "success",
        title: "Corporate Email Verified",
        description: "Verification is now pending admin approval.",
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "OTP Verification Failed",
        description: err instanceof Error ? err.message : "Invalid OTP",
      });
    } finally {
      setVerifyingOtp(false);
    }
  }

  async function handleAdminApprove() {
    if (!verification) return;
    setApproving(true);
    try {
      const res = await authFetch(`/api/v1/referrer/admin/approve/${verification.id}`, {
        method: "POST",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Approval failed");
      }
      const typed = data as AdminApproveResponse;
      setVerification(typed.verification);
      await refreshUser();
      pushToast({
        type: "success",
        title: "Verified Referrer Approved",
        description: typed.message,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Approval Failed",
        description: err instanceof Error ? err.message : "Approval failed",
      });
    } finally {
      setApproving(false);
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      {/* Header */}
      <Card padding="lg" className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-heading text-xl font-extrabold text-slate-950 sm:text-2xl">
            Corporate Referrer Verification Wizard
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Verify your official company email via 6-digit OTP. Free domains (Gmail,
            Yahoo, Outlook) are blocked automatically.
          </p>
        </div>
        <Badge variant="indigo" className="self-start px-3 py-1 sm:self-center">
          <ShieldCheck className="h-3.5 w-3.5" />
          Domain-Enforced Trust
        </Badge>
      </Card>

      {!verification && (
        <div className="rounded-2xl border border-indigo-200 bg-indigo-50/70 px-4 py-3 text-xs text-indigo-950">
          <strong>Unlock Referrals — Verify as a Referrer:</strong> Register your company below (if your company isn&apos;t listed, choose <strong>Other</strong> and type its name) and verify with your official corporate email. Once approved, you&apos;ll unlock Referrer Studio, receive referral notifications, and earn rewards per fulfilled referral.
        </div>
      )}

      {/* Official Verified Referrer ID Card Preview */}
      {verification && (
        <div
          className={`overflow-hidden rounded-2xl border p-6 shadow-sm ${
            verification.verification_status === "approved"
              ? "border-emerald-300 bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950 text-white"
              : verification.verification_status === "otp_verified_pending_admin"
                ? "border-amber-200 bg-amber-50/70"
                : "border-slate-200 bg-white"
          }`}
        >
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-4">
              <CompanyLogo companyName={verification.company_name} size="lg" />
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`font-heading text-base font-extrabold ${
                      verification.verification_status === "approved"
                        ? "text-white"
                        : "text-slate-900"
                    }`}
                  >
                    {user.full_name}
                  </span>
                  {verification.verification_status === "approved" ? (
                    <Badge variant="emerald">
                      <BadgeCheck className="h-3.5 w-3.5" />
                      Official Verified Referrer
                    </Badge>
                  ) : verification.verification_status ===
                    "otp_verified_pending_admin" ? (
                    <Badge variant="amber">
                      <Clock className="h-3.5 w-3.5" />
                      OTP Verified — Pending Admin Approval
                    </Badge>
                  ) : (
                    <Badge variant="neutral">OTP Pending</Badge>
                  )}
                </div>

                <p
                  className={`mt-1 text-xs ${
                    verification.verification_status === "approved"
                      ? "text-slate-300"
                      : "text-slate-600"
                  }`}
                >
                  {verification.company_name} •{" "}
                  {verification.department_or_title ?? "Verified Employee"} •{" "}
                  <span className="font-mono">{verification.work_email}</span>
                </p>

                {verification.verified_at && (
                  <p className="mt-1 font-mono text-[11px] text-emerald-300">
                    Verified on {new Date(verification.verified_at).toLocaleDateString()}
                  </p>
                )}
              </div>
            </div>

            {verification.verification_status === "otp_verified_pending_admin" &&
              (user.is_admin ? (
                <button
                  type="button"
                  disabled={approving}
                  onClick={handleAdminApprove}
                  className="inline-flex shrink-0 items-center gap-2 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
                >
                  {approving ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <CheckCircle2 className="h-3.5 w-3.5" />
                  )}
                  Approve Referrer (Admin)
                </button>
              ) : (
                <span className="rounded-xl border border-amber-300 bg-white px-3 py-1.5 text-xs font-medium text-amber-900">
                  Awaiting admin approval
                </span>
              ))}
          </div>
        </div>
      )}

      {/* Wizard Steps */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Step 1 & 2 */}
        <Card padding="lg" className="lg:col-span-7">
          <form onSubmit={handleSendOtp} className="space-y-4">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <Building2 className="h-4 w-4 text-indigo-600" />
              Step 1 &amp; 2: Company &amp; Corporate Email
            </div>

            <div>
              <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                Target Company
              </label>

              {selectedCompany ? (
                <div className="mt-1.5 flex items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50/70 px-3.5 py-2.5">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <CompanyLogo
                      companyName={selectedCompany.name}
                      logoUrl={selectedCompany.logo_url}
                      brandColor={selectedCompany.brand_color}
                      size="sm"
                    />
                    <div className="min-w-0">
                      <div className="truncate text-sm font-bold text-slate-900">
                        {selectedCompany.name}
                      </div>
                      <div className="truncate font-mono text-[11px] text-indigo-700">
                        {selectedCompany.allowed_email_domains
                          .map((d) => `@${d}`)
                          .join(" / ")}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setCompanySlug("");
                      setCompanySearch("");
                      setDropdownOpen(false);
                    }}
                    className="rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                  >
                    Change
                  </button>
                </div>
              ) : isOtherSelected ? (
                <div className="mt-1.5 space-y-3 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-xs font-bold text-indigo-900">
                      <Plus className="h-3.5 w-3.5 text-indigo-600" />
                      Other Company (Not Listed)
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setCompanySlug("");
                        setCustomCompanyName("");
                        setCustomCareersUrl("");
                        setCompanySearch("");
                      }}
                      className="rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                    >
                      Change
                    </button>
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold tracking-wider text-slate-600 uppercase">
                      Your Company Name
                    </label>
                    <input
                      type="text"
                      required
                      value={customCompanyName}
                      onChange={(e) => setCustomCompanyName(e.target.value)}
                      placeholder="e.g. Freshworks, Zerodha, Stripe"
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold tracking-wider text-slate-600 uppercase">
                      Company Careers URL (Optional)
                    </label>
                    <input
                      type="url"
                      value={customCareersUrl}
                      onChange={(e) => setCustomCareersUrl(e.target.value)}
                      placeholder="https://www.yourcompany.com/careers"
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
                    />
                    <p className="mt-1 text-[11px] text-slate-500">
                      Helps ReferHub automatically discover open India jobs at your company after verification.
                    </p>
                  </div>
                </div>
              ) : (
                <div className="relative mt-1.5">
                  <Search className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={companySearch}
                    onChange={(e) => {
                      setCompanySearch(e.target.value);
                      setDropdownOpen(e.target.value.trim().length > 0);
                    }}
                    onFocus={() => {
                      if (companySearch.trim().length > 0) setDropdownOpen(true);
                    }}
                    placeholder={
                      loadingCompanies
                        ? "Loading companies..."
                        : "Start typing your company name (e.g. Google, Razorpay, Freshworks)..."
                    }
                    className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pr-9 pl-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                  {companySearch && (
                    <button
                      type="button"
                      aria-label="Clear search"
                      onClick={() => {
                        setCompanySearch("");
                        setDropdownOpen(false);
                      }}
                      className="absolute top-1/2 right-3 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}

                  {dropdownOpen && trimmedSearch.length > 0 && (
                    <div className="absolute z-30 mt-1.5 w-full overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl">
                      <div className="max-h-60 divide-y divide-slate-100 overflow-y-auto">
                        {filteredCompanies.map((c) => (
                          <button
                            key={c.slug}
                            type="button"
                            onClick={() => {
                              setCompanySlug(c.slug);
                              setCompanySearch("");
                              setDropdownOpen(false);
                            }}
                            className="flex w-full items-center justify-between gap-2.5 px-3.5 py-2.5 text-left transition hover:bg-indigo-50/70"
                          >
                            <div className="flex min-w-0 items-center gap-2.5">
                              <CompanyLogo
                                companyName={c.name}
                                logoUrl={c.logo_url}
                                brandColor={c.brand_color}
                                size="sm"
                              />
                              <span className="truncate text-sm font-semibold text-slate-900">
                                {c.name}
                              </span>
                            </div>
                            <span className="shrink-0 font-mono text-[11px] text-slate-500">
                              @{c.allowed_email_domains[0] ?? `${c.slug}.com`}
                            </span>
                          </button>
                        ))}

                        <button
                          type="button"
                          onClick={() => {
                            setCompanySlug("other");
                            setCustomCompanyName(companySearch.trim());
                            setDropdownOpen(false);
                          }}
                          className="flex w-full items-center gap-2.5 bg-slate-50/80 px-3.5 py-2.5 text-left transition hover:bg-indigo-50"
                        >
                          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-indigo-100 text-indigo-700">
                            <Plus className="h-4 w-4" />
                          </span>
                          <div className="min-w-0">
                            <div className="truncate text-sm font-semibold text-indigo-700">
                              Other — &ldquo;{companySearch.trim()}&rdquo;
                            </div>
                            <div className="text-[11px] text-slate-500">
                              My company isn&apos;t listed — enter name &amp; verify work email
                            </div>
                          </div>
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              <p className="mt-2 text-xs text-slate-500">
                Required email domain:{" "}
                <span className="font-mono font-semibold text-indigo-700">
                  {domainHint}
                </span>
              </p>
            </div>

            <div>
              <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                Official Work Email
              </label>
              <input
                type="email"
                required
                value={workEmail}
                onChange={(e) => setWorkEmail(e.target.value)}
                placeholder={
                  isOtherSelected
                    ? "name@yourcompany.com"
                    : `name@${selectedCompany?.allowed_email_domains?.[0] ?? "company.com"}`
                }
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                  Title / Department
                </label>
                <input
                  type="text"
                  value={departmentTitle}
                  onChange={(e) => setDepartmentTitle(e.target.value)}
                  placeholder="e.g. SDE-2, AWS"
                  className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                  Tenure (Years)
                </label>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  max="40"
                  value={tenureYears}
                  onChange={(e) => setTenureYears(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 font-mono text-sm text-slate-900 tabular-nums focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={sendingOtp}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
            >
              {sendingOtp ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Sending 6-Digit OTP...
                </>
              ) : (
                <>
                  <Send className="h-4 w-4" />
                  Send 6-Digit OTP
                </>
              )}
            </button>
          </form>
        </Card>

        {/* Step 3: 6-Box OTP Input UI */}
        <Card padding="lg" className="lg:col-span-5">
          <form onSubmit={handleVerifyOtp} className="space-y-4">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <KeyRound className="h-4 w-4 text-indigo-600" />
              Step 3: Enter 6-Digit OTP
            </div>

            {devOtpPreview && (
              <div className="rounded-xl border border-indigo-200 bg-indigo-50 p-3 text-xs text-indigo-900">
                <div className="font-semibold">Local Dev OTP Preview:</div>
                <div className="mt-1 flex items-center justify-between">
                  <span className="font-mono text-base font-bold tracking-widest text-indigo-700">
                    {devOtpPreview}
                  </span>
                  <button
                    type="button"
                    onClick={() => setOtpDigits(devOtpPreview.split("").slice(0, 6))}
                    className="rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-700"
                  >
                    Auto-fill
                  </button>
                </div>
              </div>
            )}

            <div>
              <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                Verification Code
              </label>
              <div className="mt-2 grid grid-cols-6 gap-2">
                {otpDigits.map((digit, idx) => (
                  <input
                    key={idx}
                    ref={(el) => {
                      inputRefs.current[idx] = el;
                    }}
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    value={digit}
                    onChange={(e) => handleOtpDigitChange(idx, e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Backspace" && !otpDigits[idx] && idx > 0) {
                        inputRefs.current[idx - 1]?.focus();
                      }
                    }}
                    className="h-12 w-full rounded-xl border border-slate-200 bg-slate-50 text-center font-mono text-lg font-bold text-slate-900 focus:border-indigo-600 focus:bg-white focus:outline-none"
                  />
                ))}
              </div>
            </div>

            <button
              type="submit"
              disabled={
                verifyingOtp ||
                otpCode.length !== 6 ||
                (!otpSent && verification?.verification_status !== "unverified")
              }
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {verifyingOtp ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Verifying...
                </>
              ) : (
                <>
                  <CheckCircle2 className="h-4 w-4" />
                  Verify Corporate OTP
                </>
              )}
            </button>
          </form>
        </Card>
      </div>
    </div>
  );
}
