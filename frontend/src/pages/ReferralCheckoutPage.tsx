import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  ArrowUpRight,
  Bell,
  Briefcase,
  CheckCircle2,
  CreditCard,
  ExternalLink,
  FileText,
  Loader2,
  Lock,
  MapPin,
  ShieldCheck,
  Sparkles,
  UploadCloud,
  Wallet,
} from "lucide-react";
import { Badge, Card, CompanyLogo, SkeletonCard, useToast } from "../components/ui";
import ProUpgradeModal from "../components/ProUpgradeModal";
import { useAuth } from "../context/AuthContext";
import { apiUrl } from "../services/apiBase";
import {
  confirmAppleInAppPurchase,
  confirmRazorpayOrSandboxPayment,
  detectRuntimePlatform,
  payWithWalletCredit,
} from "../services/paymentRouter";
import type {
  CheckoutJobLookupOut,
  GeneratePitchResponse,
  HydrateDescriptionResponse,
  MatchPreviewOut,
  ReferralRequestOut,
  ResumeUploadResponse,
} from "../types/job";

const MAX_RESUME_BYTES = 5 * 1024 * 1024;

interface ReferralCheckoutPageProps {
  onBackToJobs: () => void;
  onNavigateToLogin: () => void;
  onNavigateToProfile: () => void;
  onSuccessNavigate: () => void;
}

export default function ReferralCheckoutPage({
  onBackToJobs,
  onNavigateToLogin,
  onNavigateToProfile,
  onSuccessNavigate,
}: ReferralCheckoutPageProps) {
  const { user, authFetch, refreshUser } = useAuth();
  const { pushToast } = useToast();
  const runtimePlatform = detectRuntimePlatform();

  const [queryParams, setQueryParams] = useState(() => {
    const sp = new URLSearchParams(window.location.search);
    return {
      orgName: (sp.get("orgName") || "").trim(),
      externalJobId: (sp.get("externalJobId") || "").trim(),
    };
  });

  const [job, setJob] = useState<CheckoutJobLookupOut | null>(null);
  const [loadingJob, setLoadingJob] = useState(true);
  const [hydratingDescription, setHydratingDescription] = useState(false);
  const [lookupError, setLookupError] = useState<string | null>(null);

  const [matchPreview, setMatchPreview] = useState<MatchPreviewOut | null>(null);
  const [candidatePitch, setCandidatePitch] = useState("");
  const [endorsementPitch, setEndorsementPitch] = useState("");
  const [showPitchEditor, setShowPitchEditor] = useState(false);

  const [uploadingResume, setUploadingResume] = useState(false);
  const [saveAsDefaultResume, setSaveAsDefaultResume] = useState(false);
  const [uploadedResumeOverride, setUploadedResumeOverride] = useState<{
    filename: string;
    url: string;
    updatedAt: number;
  } | null>(null);
  const resumeInputRef = useRef<HTMLInputElement>(null);
  const [useWalletCredits, setUseWalletCredits] = useState(false);
  const [noDuplicateConfirmed, setNoDuplicateConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [requestingWaitlist, setRequestingWaitlist] = useState(false);
  const [confirmedRequest, setConfirmedRequest] = useState<ReferralRequestOut | null>(
    null
  );
  const [shortlistInfo, setShortlistInfo] = useState<{
    score: number;
    base_score: number;
    is_tailored: boolean;
    fit_label: string;
    hard_gaps: string[];
    skills_without_bullet_proof: string[];
    missing_keyword_count: number;
    locked: boolean;
  } | null>(null);
  const [proModalOpen, setProModalOpen] = useState(false);
  const [attachedJobResumeId, setAttachedJobResumeId] = useState<string | null>(() =>
    new URLSearchParams(window.location.search).get("job_resume_id")
  );
  const [attachedResumeMeta, setAttachedResumeMeta] = useState<{
    id: string;
    template_id: "classic" | "modern" | "market";
    tailored_score: number;
  } | null>(null);
  const [previewingTailoredPdf, setPreviewingTailoredPdf] = useState(false);

  const TEMPLATE_LABELS: Record<string, string> = {
    market: "Top Market (FAANG)",
    classic: "Classic ATS",
    modern: "Modern Tech",
  };

  useEffect(() => {
    if (!user || !attachedJobResumeId) {
      setAttachedResumeMeta(null);
      return;
    }
    let active = true;
    authFetch(`/api/v1/job-resumes/${attachedJobResumeId}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((d) => {
        if (active && d?.id) {
          setAttachedResumeMeta({
            id: String(d.id),
            template_id: (["classic", "modern", "market"].includes(d.template_id) ? d.template_id : "classic") as "classic" | "modern" | "market",
            tailored_score: Number(d.tailored_score ?? 0),
          });
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [user, attachedJobResumeId, authFetch]);

  useEffect(() => {
    if (!user || !job?.id) return;
    let active = true;
    authFetch(`/api/v1/jobs/${job.id}/resume-score`)
      .then((res) => (res.ok ? res.json() : null))
      .then((d) => {
        if (active && d) {
          setShortlistInfo({
            score: Number(d.overall_score ?? d.score ?? 0),
            base_score: Number(d.base_score ?? d.overall_score ?? d.score ?? 0),
            is_tailored: Boolean(d.is_tailored),
            fit_label: String(d.fit_label || ""),
            hard_gaps: Array.isArray(d.hard_gaps) ? d.hard_gaps.map(String) : [],
            skills_without_bullet_proof: Array.isArray(d.skills_without_bullet_proof)
              ? d.skills_without_bullet_proof.map(String)
              : [],
            missing_keyword_count: Number(d.missing_keyword_count ?? 0),
            locked: Boolean(d.locked),
          });
          if (d.job_resume_id && !attachedJobResumeId) {
            setAttachedJobResumeId(String(d.job_resume_id));
          }
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [user, job?.id, authFetch]);

  useEffect(() => {
    const syncFromUrl = () => {
      const sp = new URLSearchParams(window.location.search);
      setQueryParams({
        orgName: (sp.get("orgName") || "").trim(),
        externalJobId: (sp.get("externalJobId") || "").trim(),
      });
      setAttachedJobResumeId(sp.get("job_resume_id"));
    };
    window.addEventListener("popstate", syncFromUrl);
    return () => window.removeEventListener("popstate", syncFromUrl);
  }, []);

  const loadLookup = useCallback(async () => {
    if (!queryParams.orgName || !queryParams.externalJobId) {
      setLoadingJob(false);
      setJob(null);
      setLookupError("Missing orgName or externalJobId in the checkout link.");
      return;
    }

    setLoadingJob(true);
    setLookupError(null);
    try {
      const qs = new URLSearchParams({
        orgName: queryParams.orgName,
        externalJobId: queryParams.externalJobId,
      });
      const res = await fetch(apiUrl(`/api/v1/jobs/lookup-for-checkout?${qs.toString()}`));
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "This role was not found or has closed.");
      }
      setJob(data as CheckoutJobLookupOut);
    } catch (err) {
      setJob(null);
      setLookupError(
        err instanceof Error ? err.message : "This role has closed or is unavailable."
      );
    } finally {
      setLoadingJob(false);
    }
  }, [queryParams.orgName, queryParams.externalJobId]);

  useEffect(() => {
    loadLookup();
  }, [loadLookup]);

  // Progressive background hydration strictly for About the role when DB description is empty/stubbed
  useEffect(() => {
    if (!job?.id || !job.needs_description_hydration) {
      setHydratingDescription(false);
      return;
    }

    let active = true;
    const controller = new AbortController();
    const abortTimer = window.setTimeout(() => controller.abort(), 5000);
    setHydratingDescription(true);

    fetch(apiUrl(`/api/v1/jobs/${job.id}/hydrate-description`), {
      method: "POST",
      signal: controller.signal,
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: HydrateDescriptionResponse | null) => {
        if (!active) return;
        setJob((prev) => {
          if (!prev || prev.id !== job.id) return prev;
          if (data && data.hydrated && data.description) {
            return {
              ...prev,
              description: data.description,
              required_skills:
                data.required_skills.length > 0
                  ? data.required_skills
                  : prev.required_skills,
              qualifications:
                data.qualifications.length > 0
                  ? data.qualifications
                  : prev.qualifications,
              min_experience_years:
                data.min_experience_years ?? prev.min_experience_years,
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
          setJob((prev) =>
            prev && prev.id === job.id
              ? { ...prev, needs_description_hydration: false }
              : prev
          );
        }
      })
      .finally(() => {
        window.clearTimeout(abortTimer);
        if (active) setHydratingDescription(false);
      });

    return () => {
      active = false;
      window.clearTimeout(abortTimer);
      controller.abort();
    };
  }, [job?.id, job?.needs_description_hydration]);

  const profilePct = user?.candidate_profile?.completion_percentage ?? 0;
  const meetsProfileGate = Boolean(user?.candidate_profile?.meets_referral_gate);
  const walletBalance = user?.wallet_credits_inr ?? 0;
  const profileResumeUrl = user?.candidate_profile?.resume_url ?? null;
  const activeResumeRelativeUrl =
    uploadedResumeOverride?.url ?? profileResumeUrl ?? null;
  const resumePdfUrl = uploadedResumeOverride
    ? apiUrl(
        `${uploadedResumeOverride.url}${uploadedResumeOverride.url.includes("?") ? "&" : "?"}_r=${uploadedResumeOverride.updatedAt}`
      )
    : profileResumeUrl
      ? apiUrl(profileResumeUrl)
      : null;

  // Fetch match preview & AI endorsement pitch quietly once authenticated & profile ready
  useEffect(() => {
    if (!job || !user || !meetsProfileGate) return;
    let active = true;

    async function loadFit() {
      try {
        const res = await authFetch(`/api/v1/referrals/preview-match/${job!.id}`);
        if (!res.ok || !active) return;
        const previewData: MatchPreviewOut = await res.json();
        if (!active) return;
        setMatchPreview(previewData);
        setCandidatePitch((prev) => prev || previewData.default_pitch || "");

        const pRes = await authFetch("/api/v1/referrals/generate-pitch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ job_id: job!.id }),
        });
        if (pRes.ok && active) {
          const pData: GeneratePitchResponse = await pRes.json();
          setEndorsementPitch((prev) => prev || pData.endorsement_pitch || "");
        }
      } catch {
        // non-blocking optional enrichment
      }
    }
    loadFit();
    return () => {
      active = false;
    };
  }, [job, user, meetsProfileGate, authFetch]);

  async function handleInlineResumeUpload(file: File) {
    const isPdf =
      file.name.toLowerCase().endsWith(".pdf") ||
      file.type === "application/pdf";
    if (!isPdf) {
      pushToast({
        type: "error",
        title: "Invalid file type",
        description: "Please upload a valid .pdf resume document.",
      });
      return;
    }
    if (file.size <= 0 || file.size > MAX_RESUME_BYTES) {
      pushToast({
        type: "error",
        title: "File exceeds 5 MB limit",
        description: "Please choose a PDF smaller than 5 MB.",
      });
      return;
    }
    setUploadingResume(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await authFetch(
        `/api/v1/profile/resume?save_to_profile=${saveAsDefaultResume}`,
        {
          method: "POST",
          body: formData,
        }
      );
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json?.detail || "Resume upload failed");
      const uploaded = json as ResumeUploadResponse;
      const newFilename =
        uploaded.resume_filename ||
        uploaded.profile?.resume_filename ||
        file.name;
      const newUrl =
        uploaded.resume_url || uploaded.profile?.resume_url || "";
      if (newUrl) {
        setUploadedResumeOverride({
          filename: newFilename,
          url: newUrl,
          updatedAt: Date.now(),
        });
      }
      if (saveAsDefaultResume) {
        await refreshUser();
      }
      pushToast({
        type: "success",
        title: "Resume Updated",
        description: `${newFilename} will be sent with this referral request.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Upload failed",
        description: err instanceof Error ? err.message : "Could not upload resume",
      });
    } finally {
      setUploadingResume(false);
      if (resumeInputRef.current) {
        resumeInputRef.current.value = "";
      }
    }
  }

  async function handleUnlockWaitlist() {
    if (!job) return;
    if (!user) {
      onNavigateToLogin();
      return;
    }
    setRequestingWaitlist(true);
    try {
      const res = await authFetch(`/api/v1/companies/${job.company_id}/request-referrer`, {
        method: "POST",
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json?.detail || "Could not join waitlist");
      pushToast({
        type: "success",
        title: "Alert Activated",
        description: `We will notify you as soon as a ${job.company_name} employee verifies.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Waitlist Error",
        description: err instanceof Error ? err.message : "Could not join waitlist",
      });
    } finally {
      setRequestingWaitlist(false);
    }
  }

  async function handleCheckoutSubmit() {
    if (!job) return;
    if (!user) {
      onNavigateToLogin();
      return;
    }
    if (!meetsProfileGate) {
      onNavigateToProfile();
      return;
    }

    const finalPitch =
      candidatePitch.trim() ||
      matchPreview?.default_pitch ||
      `Interested in ${job.title} (${job.external_job_id}) at ${job.company_name}. Please review my attached resume for a verified referral.`;

    setSubmitting(true);
    try {
      if (useWalletCredits && walletBalance >= job.total_payable_inr) {
        const confirmed = await payWithWalletCredit(authFetch, {
          jobId: job.id,
          candidatePitch: finalPitch,
          endorsementPitch: endorsementPitch.trim() || finalPitch,
          resumeUrl: activeResumeRelativeUrl || undefined,
        });
        await refreshUser();
        setConfirmedRequest(confirmed);
        pushToast({
          type: "success",
          title: "Paid with Wallet Credits",
          description: `Broadcast to verified ${job.company_name} referrers. 24h SLA started.`,
        });
        return;
      }

      const orderRes = await authFetch("/api/v1/referrals/create-order", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: job.id,
          candidate_pitch: finalPitch,
          endorsement_pitch: endorsementPitch.trim() || finalPitch,
          resume_url: activeResumeRelativeUrl,
          job_resume_id: attachedJobResumeId || undefined,
        }),
      });
      const orderData = await orderRes.json().catch(() => ({}));
      if (!orderRes.ok) {
        throw new Error(orderData?.detail || "Could not initialize checkout order");
      }

      const confirmed =
        runtimePlatform === "ios"
          ? await confirmAppleInAppPurchase(
              authFetch,
              orderData.referral_request_id,
              { simulateNativeSheet: false }
            )
          : await confirmRazorpayOrSandboxPayment(authFetch, orderData, {
              simulateFailure: false,
            });

      await refreshUser();
      setConfirmedRequest(confirmed);
      pushToast({
        type: "success",
        title: "Referral Request Broadcast Live",
        description: `Held safely in escrow. Verified ${job.company_name} employees notified.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Checkout Cancelled",
        description: err instanceof Error ? err.message : "Payment could not be completed",
      });
    } finally {
      setSubmitting(false);
    }
  }

  if (loadingJob) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-4 lg:col-span-8">
            <SkeletonCard rows={3} />
            <SkeletonCard rows={6} />
          </div>
          <div className="lg:col-span-4">
            <SkeletonCard rows={5} />
          </div>
        </div>
      </div>
    );
  }

  if (lookupError || !job) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-14 sm:px-6">
        <Card padding="lg" className="text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-rose-50 text-rose-600">
            <AlertCircle className="h-6 w-6" />
          </div>
          <h1 className="mt-4 font-heading text-xl font-bold text-slate-900">
            This role has closed
          </h1>
          <p className="mt-2 text-sm text-slate-600">
            {lookupError ||
              "We could not find an active referral requisition matching this link."}
          </p>
          <button
            type="button"
            onClick={onBackToJobs}
            className="mt-6 inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            <ArrowLeft className="h-4 w-4" />
            Browse Active Verified Jobs
          </button>
        </Card>
      </div>
    );
  }

  const paragraphs = job.description
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean);
  const canUseWallet = Boolean(user && walletBalance >= job.total_payable_inr);

  return (
    <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 lg:px-8">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={onBackToJobs}
          className="inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition hover:bg-slate-200/60 hover:text-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Verified Jobs
        </button>
        <span className="font-mono text-[11px] text-slate-400">
          Req ID: {job.external_job_id}
        </span>
      </div>

      {confirmedRequest && (
        <Card
          padding="lg"
          className="mb-6 border-emerald-200 bg-gradient-to-r from-emerald-50 to-white"
        >
          <div className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-600 text-white">
                <CheckCircle2 className="h-5 w-5" />
              </div>
              <div>
                <h2 className="font-heading text-base font-bold text-slate-950">
                  Referral Request Live — 24h SLA Active
                </h2>
                <p className="mt-0.5 text-xs text-slate-600">
                  Verified {job.company_name} referrers have been notified for{" "}
                  <span className="font-semibold text-slate-800">{job.title}</span>.
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={onSuccessNavigate}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              Track in My Referrals
              <ArrowUpRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* LEFT COLUMN (~65%): Full Original Job Summary & Posting */}
        <div className="space-y-5 lg:col-span-8">
          <Card padding="lg">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
              <CompanyLogo
                companyName={job.company_name}
                logoUrl={job.company_logo_url}
                size="lg"
              />
              <div className="min-w-0 flex-1 space-y-2">
                <div className="text-xs font-bold tracking-wider text-indigo-600 uppercase">
                  {job.company_name}
                </div>
                <h1 className="font-heading text-xl leading-snug font-extrabold text-slate-950 sm:text-2xl">
                  {job.title}
                </h1>

                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-slate-500">
                  <span className="font-medium text-slate-700">
                    {job.company_name} · Job ID:{" "}
                    <span className="font-mono">{job.external_job_id}</span>
                    {job.posted_at ? ` · ${job.posted_at}` : ""}
                  </span>
                  <span className="inline-flex items-center gap-1 text-slate-600">
                    <MapPin className="h-3.5 w-3.5 text-slate-400" />
                    {job.location}
                  </span>
                  <a
                    href={job.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-semibold text-indigo-600 hover:text-indigo-800 hover:underline"
                  >
                    Review original
                    <ExternalLink className="h-3 w-3" />
                  </a>
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {job.is_referral_available ? (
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
                  {job.work_mode &&
                    job.work_mode.toLowerCase() !== "not specified" && (
                      <Badge variant="neutral">{job.work_mode}</Badge>
                    )}
                  <Badge variant="neutral">
                    <Briefcase className="h-3 w-3" />
                    {job.employment_type}
                  </Badge>
                  {job.min_experience_years !== null && (
                    <Badge variant="amber" className="font-mono tabular-nums">
                      {job.min_experience_years}+ years
                    </Badge>
                  )}
                </div>
              </div>
            </div>
          </Card>

          <Card padding="lg" className="space-y-6">
            <div>
              <h2 className="font-heading text-base font-bold text-slate-900">
                About the role
              </h2>
              {hydratingDescription && paragraphs.length === 0 ? (
                <div className="mt-3 animate-pulse space-y-2.5" aria-busy="true">
                  <div className="h-3.5 w-3/4 rounded bg-slate-200" />
                  <div className="h-3.5 w-full rounded bg-slate-200/80" />
                  <div className="h-3.5 w-5/6 rounded bg-slate-200/80" />
                  <div className="h-3.5 w-2/3 rounded bg-slate-200/70" />
                  <div className="h-3.5 w-4/5 rounded bg-slate-200/70" />
                </div>
              ) : paragraphs.length > 0 ? (
                <div className="mt-3 space-y-3.5 text-sm leading-relaxed text-slate-700">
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
                    const hasMixedBullets = lines.some((ln) => /^[•\-*]/.test(ln));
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
                              <p key={lIdx} className="font-medium text-slate-800">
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
                </div>
              ) : (
                <div className="mt-3 flex flex-col items-start justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50/70 p-4 sm:flex-row sm:items-center">
                  <div className="text-xs text-amber-950">
                    <div className="font-bold">
                      Unable to auto-load full description
                    </div>
                    <p className="mt-0.5 text-amber-800">
                      {job.company_name}&apos;s portal temporarily blocked automated reading. Open the original requisition to read the full posting.
                    </p>
                  </div>
                  <a
                    href={job.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
                  >
                    Review original
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </div>
              )}
            </div>

            {job.required_skills.length > 0 && (
              <div className="border-t border-slate-100 pt-5">
                <h2 className="font-heading text-base font-bold text-slate-900">
                  Required skills
                </h2>
                <div className="mt-3 flex flex-wrap gap-2">
                  {job.required_skills.map((skill) => (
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

            {job.qualifications.length > 0 && (
              <div className="border-t border-slate-100 pt-5">
                <h2 className="font-heading text-base font-bold text-slate-900">
                  Qualifications
                </h2>
                <ul className="mt-3 list-disc space-y-2 pl-5 text-sm leading-relaxed text-slate-700">
                  {job.qualifications.map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </div>
            )}
          </Card>
        </div>

        {/* RIGHT COLUMN (~35%): Sticky Checkout & Resume Card */}
        <div className="lg:col-span-4">
          <Card
            padding="lg"
            className="space-y-5 border-slate-200/90 shadow-sm lg:sticky lg:top-20"
          >
            {/* Selected Job Mini-Header */}
            <div className="flex items-start gap-3 border-b border-slate-100 pb-4">
              <CompanyLogo
                companyName={job.company_name}
                logoUrl={job.company_logo_url}
                size="sm"
              />
              <div className="min-w-0 flex-1">
                <div className="truncate font-heading text-sm font-bold text-slate-900">
                  {job.title}
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {job.company_name} ·{" "}
                  <span className="font-mono">{job.external_job_id}</span>
                  {job.posted_at ? ` · ${job.posted_at}` : ""}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                  <span>{job.location}</span>
                  <span>·</span>
                  <a
                    href={job.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-0.5 font-semibold text-indigo-600 hover:underline"
                  >
                    Review original
                    <ExternalLink className="h-2.5 w-2.5" />
                  </a>
                </div>
              </div>
            </div>

            {/* Candidate Resume Box */}
            <div className="rounded-2xl border border-slate-200 bg-slate-50/80 p-3.5">
              {user ? (
                <div className="space-y-2.5">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-sm font-bold text-slate-900">
                      <span className="truncate">{user.full_name}’s resume</span>
                      {shortlistInfo ? (
                        <Badge
                          variant={
                            shortlistInfo.score >= 80
                              ? "emerald"
                              : shortlistInfo.score >= 60
                                ? "amber"
                                : "rose"
                          }
                          className="font-mono text-[10px]"
                        >
                          ATS Score: {attachedResumeMeta?.tailored_score || shortlistInfo.score}%
                          {shortlistInfo.fit_label ? ` · ${shortlistInfo.fit_label}` : ""}
                        </Badge>
                      ) : null}
                    </div>
                    {(attachedJobResumeId || shortlistInfo?.is_tailored) &&
                    shortlistInfo &&
                    (attachedResumeMeta?.tailored_score || shortlistInfo.score) >
                      shortlistInfo.base_score ? (
                      <p className="mt-0.5 text-[11px] font-medium text-emerald-700">
                        Up from {shortlistInfo.base_score}% on master resume
                        {attachedResumeMeta?.template_id
                          ? ` · ${TEMPLATE_LABELS[attachedResumeMeta.template_id] || "ATS"}`
                          : ""}
                      </p>
                    ) : (
                      <p className="mt-0.5 text-[11px] leading-relaxed text-slate-500">
                        {attachedJobResumeId
                          ? `Your tailored ${TEMPLATE_LABELS[attachedResumeMeta?.template_id || "classic"] || "ATS"} PDF will be shared directly with the referrer.`
                          : "This resume and your candidate details will be shared with the referrer."}
                      </p>
                    )}
                  </div>

                  {shortlistInfo && shortlistInfo.hard_gaps.length > 0 && (
                    <div className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900">
                      {shortlistInfo.hard_gaps[0]} Referrer shortlist chance may be lower.
                    </div>
                  )}

                  {shortlistInfo &&
                    shortlistInfo.hard_gaps.length === 0 &&
                    shortlistInfo.skills_without_bullet_proof.length > 0 && (
                      <div className="rounded-lg border border-indigo-200 bg-indigo-50/70 px-2.5 py-1.5 text-[11px] text-indigo-900">
                        Tip: Mention{" "}
                        <strong>{shortlistInfo.skills_without_bullet_proof.slice(0, 2).join(", ")}</strong>{" "}
                        in a Work Experience bullet to boost recruiter confidence.
                      </div>
                    )}

                  <input
                    ref={resumeInputRef}
                    type="file"
                    accept="application/pdf,.pdf"
                    disabled={uploadingResume}
                    className="sr-only"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) handleInlineResumeUpload(f);
                    }}
                  />

                  <div className="flex flex-wrap items-center gap-2">
                    {attachedJobResumeId ? (
                      <button
                        type="button"
                        disabled={previewingTailoredPdf}
                        onClick={async () => {
                          setPreviewingTailoredPdf(true);
                          try {
                            const tpl = attachedResumeMeta?.template_id || "classic";
                            const r = await authFetch(
                              `/api/v1/job-resumes/${attachedJobResumeId}/pdf?template=${tpl}&inline=true`
                            );
                            if (!r.ok) throw new Error("Could not load tailored PDF");
                            const blob = await r.blob();
                            const url = URL.createObjectURL(blob);
                            window.open(url, "_blank", "noopener,noreferrer");
                          } catch {
                            pushToast({ type: "error", title: "Could not preview tailored PDF" });
                          } finally {
                            setPreviewingTailoredPdf(false);
                          }
                        }}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-800 shadow-2xs transition hover:bg-emerald-100 disabled:opacity-60"
                      >
                        <FileText className="h-3.5 w-3.5" />
                        {previewingTailoredPdf ? "Opening PDF..." : "View Tailored PDF"}
                      </button>
                    ) : resumePdfUrl ? (
                      <a
                        href={resumePdfUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-indigo-700 shadow-2xs transition hover:bg-indigo-50"
                      >
                        <FileText className="h-3.5 w-3.5" />
                        View PDF
                      </a>
                    ) : null}
                    <button
                      type="button"
                      disabled={uploadingResume}
                      onClick={() => resumeInputRef.current?.click()}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 shadow-2xs transition hover:bg-slate-100 disabled:opacity-60"
                    >
                      {uploadingResume ? (
                        <>
                          <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-600" />
                          Uploading new resume...
                        </>
                      ) : (
                        <>
                          <UploadCloud className="h-3.5 w-3.5 text-slate-500" />
                          {resumePdfUrl ? "Update resume" : "Upload Resume PDF"}
                        </>
                      )}
                    </button>
                  </div>

                  {uploadedResumeOverride && (
                    <div className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                      <span className="truncate">
                        Updated · {uploadedResumeOverride.filename}
                      </span>
                    </div>
                  )}

                  <label className="flex cursor-pointer items-center gap-2 text-[11px] text-slate-600">
                    <input
                      type="checkbox"
                      checked={saveAsDefaultResume}
                      onChange={(e) => setSaveAsDefaultResume(e.target.checked)}
                      className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                    />
                    <span>Save as my default profile resume</span>
                  </label>

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 pt-2 text-[11px]">
                    <button
                      type="button"
                      onClick={() => {
                        if (!user) {
                          onNavigateToLogin();
                          return;
                        }
                        if (shortlistInfo?.locked) {
                          setProModalOpen(true);
                          return;
                        }
                        const returnTo = `${window.location.pathname}${window.location.search}`;
                        const target = `/jobs/${job.id}/tailor-resume?returnTo=${encodeURIComponent(returnTo)}`;
                        window.history.pushState({}, "", target);
                        window.dispatchEvent(new PopStateEvent("popstate"));
                      }}
                      className="inline-flex items-center gap-1 font-semibold text-indigo-700 hover:underline"
                    >
                      {shortlistInfo?.locked ? (
                        <Lock className="h-3 w-3" />
                      ) : (
                        <Sparkles className="h-3 w-3 text-indigo-600" />
                      )}
                      {attachedJobResumeId
                        ? "Tailor / Edit Resume"
                        : shortlistInfo?.locked
                          ? "Tailor Resume (Pro · ₹49/mo)"
                          : "Tailor Resume for This Job"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setShowPitchEditor((v) => !v)}
                      className="font-semibold text-indigo-600 hover:underline"
                    >
                      {showPitchEditor ? "Hide note" : "Edit note"}
                    </button>
                  </div>

                  {showPitchEditor && (
                    <textarea
                      rows={3}
                      value={candidatePitch}
                      onChange={(e) => setCandidatePitch(e.target.value)}
                      placeholder="Short pitch to help the employee referrer..."
                      className="w-full rounded-xl border border-slate-200 bg-white p-2.5 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
                    />
                  )}
                </div>
              ) : (
                <div className="space-y-1.5">
                  <div className="text-sm font-bold text-slate-900">
                    Sign in to attach your resume
                  </div>
                  <p className="text-xs text-slate-500">
                    Your resume and candidate details will be shared with verified{" "}
                    {job.company_name} employees upon checkout.
                  </p>
                </div>
              )}
            </div>

            {/* Itemized Price Breakdown */}
            <div className="space-y-2.5 text-sm">
              <div className="flex items-center justify-between text-slate-600">
                <span>Referral fee</span>
                <span className="font-mono font-medium text-slate-900 tabular-nums">
                  ₹{job.referral_fee_inr.toFixed(2)}
                </span>
              </div>
              <div className="flex items-center justify-between text-slate-600">
                <span>GST ({Math.round(job.gst_rate * 100)}%)</span>
                <span className="font-mono font-medium text-slate-900 tabular-nums">
                  ₹{job.gst_amount_inr.toFixed(2)}
                </span>
              </div>
              <div className="flex items-center justify-between text-slate-600">
                <span>Platform fee</span>
                <span className="font-mono font-medium text-slate-900 tabular-nums">
                  ₹{job.platform_fee_inr.toFixed(2)}
                </span>
              </div>
              <div className="flex items-center justify-between border-t border-slate-200 pt-3 text-base font-bold text-slate-950">
                <span>Total to pay</span>
                <span className="font-mono tabular-nums">
                  ₹{job.total_payable_inr.toFixed(2)}
                </span>
              </div>
            </div>

            {/* 1-Click Pay with Wallet Credits toggle */}
            {canUseWallet && (
              <label className="flex cursor-pointer items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50/70 px-3 py-2.5 text-xs">
                <span className="flex items-center gap-2 font-semibold text-emerald-950">
                  <input
                    type="checkbox"
                    checked={useWalletCredits}
                    onChange={(e) => setUseWalletCredits(e.target.checked)}
                    className="h-4 w-4 rounded border-emerald-400 text-emerald-600 focus:ring-emerald-500"
                  />
                  <Wallet className="h-3.5 w-3.5 text-emerald-700" />
                  Pay with Wallet Credits
                </span>
                <span className="font-mono font-bold text-emerald-700 tabular-nums">
                  ₹{walletBalance.toFixed(2)} avail
                </span>
              </label>
            )}

            {/* Scam-Shield Trust Strip */}
            <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-3.5 py-3 text-xs text-emerald-950">
              <div className="flex items-start gap-2 font-semibold">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                <span>Escrow-Held Guarantee · 24h Auto-Refund via Razorpay</span>
              </div>
              <div className="flex items-start gap-2 font-semibold">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                <span>Verified Work-Email Referrers · Timestamped ATS Proof</span>
              </div>
              <p className="pl-6 text-[11px] text-emerald-800">
                Never pay individuals on WhatsApp — funds stay in escrow until verified proof is uploaded.
              </p>
            </div>

            {/* Required Pre-Referral Duplicate Application Check */}
            {job.is_referral_available && user && meetsProfileGate && (
              <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={noDuplicateConfirmed}
                  onChange={(e) => setNoDuplicateConfirmed(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                <span>
                  I confirm I have <strong>NOT</strong> directly applied to this exact requisition ID in the past 6 months.
                </span>
              </label>
            )}

            {/* Primary Checkout CTA */}
            {!job.is_referral_available ? (
              <button
                type="button"
                disabled={requestingWaitlist}
                onClick={handleUnlockWaitlist}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-amber-600 px-4 py-3 text-sm font-bold text-white shadow-xs transition hover:bg-amber-700 disabled:opacity-60"
              >
                {requestingWaitlist ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Bell className="h-4 w-4" />
                )}
                Unlock Referrals at {job.company_name}
              </button>
            ) : !user ? (
              <button
                type="button"
                onClick={onNavigateToLogin}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-sm font-bold text-white shadow-xs transition hover:bg-indigo-700"
              >
                <CreditCard className="h-4 w-4" />
                Sign in to continue to payment
              </button>
            ) : !meetsProfileGate ? (
              <button
                type="button"
                onClick={onNavigateToProfile}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-amber-600 px-4 py-3 text-sm font-bold text-white shadow-xs transition hover:bg-amber-700"
              >
                Complete Profile ({profilePct}% / 80%) to Continue
              </button>
            ) : (
              <button
                type="button"
                disabled={submitting || Boolean(confirmedRequest) || !noDuplicateConfirmed}
                onClick={handleCheckoutSubmit}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-sm font-bold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
              >
                {submitting ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Processing Escrow...
                  </>
                ) : useWalletCredits && canUseWallet ? (
                  <>
                    <Wallet className="h-4 w-4" />
                    Pay with Wallet Credits
                  </>
                ) : (
                  <>
                    <CreditCard className="h-4 w-4" />
                    Continue to payment
                  </>
                )}
              </button>
            )}

            <div className="flex items-center justify-center gap-1.5 text-[11px] font-medium text-slate-400">
              <Lock className="h-3 w-3" />
              <span>Secure checkout with Razorpay</span>
            </div>
          </Card>
          <ProUpgradeModal
            open={proModalOpen}
            onClose={() => setProModalOpen(false)}
            teaserScore={shortlistInfo?.score}
            missingCount={shortlistInfo?.missing_keyword_count}
            onUpgraded={() => {
              setShortlistInfo((prev) => (prev ? { ...prev, locked: false } : prev));
              if (job) {
                const returnTo = `${window.location.pathname}${window.location.search}`;
                const target = `/jobs/${job.id}/tailor-resume?returnTo=${encodeURIComponent(returnTo)}`;
                window.history.pushState({}, "", target);
                window.dispatchEvent(new PopStateEvent("popstate"));
              }
            }}
          />
        </div>
      </div>
    </div>
  );
}
