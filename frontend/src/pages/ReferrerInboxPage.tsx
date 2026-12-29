import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  BadgeCheck,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileText,
  Inbox,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Timer,
  UploadCloud,
  UserCheck,
} from "lucide-react";
import { apiUrl } from "../services/apiBase";
import {
  Badge,
  Card,
  CompanyLogo,
  EmptyState,
  MatchScoreRing,
  Modal,
  SkeletonCard,
  useToast,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import type { CandidateSnapshotForReferrer, ReferralRequestOut } from "../types/job";

interface ReferrerInboxPageProps {
  onNavigateToLogin: () => void;
  onNavigateToVerify: () => void;
  onNavigateToEarnings: () => void;
}

function formatCountdown(expiresAt: string | null, nowMs: number): string {
  if (!expiresAt) return "—";
  const diffSec = Math.max(
    0,
    Math.floor((new Date(expiresAt).getTime() - nowMs) / 1000)
  );
  const hrs = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  return `${String(hrs).padStart(2, "0")}h ${String(mins).padStart(2, "0")}m ${String(
    secs
  ).padStart(2, "0")}s`;
}

export default function ReferrerInboxPage({
  onNavigateToLogin,
  onNavigateToVerify,
  onNavigateToEarnings,
}: ReferrerInboxPageProps) {
  const { user, loading: authLoading, authFetch } = useAuth();
  const { pushToast } = useToast();

  const [requests, setRequests] = useState<ReferralRequestOut[]>([]);
  const [loading, setLoading] = useState(false);
  const [sortBy, setSortBy] = useState<"match_desc" | "expiring_soon">("match_desc");
  const [fastTrackOnly, setFastTrackOnly] = useState(false);
  const [claimingId, setClaimingId] = useState<string | null>(null);
  const [submittingProofId, setSubmittingProofId] = useState<string | null>(null);
  const [proofFiles, setProofFiles] = useState<Record<string, File | null>>({});
  const [proofRefIds, setProofRefIds] = useState<Record<string, string>>({});
  const [proofNotes, setProofNotes] = useState<Record<string, string>>({});
  const [resumeModalCandidate, setResumeModalCandidate] =
    useState<CandidateSnapshotForReferrer | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const isApprovedReferrer =
    user?.referrer_verification?.verification_status === "approved";

  const loadInbox = useCallback(async () => {
    if (!user || !isApprovedReferrer) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await authFetch(`/api/v1/referrals/referrer-inbox?sort_by=${sortBy}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to load referrer inbox");
      }
      setRequests(data as ReferralRequestOut[]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load inbox");
    } finally {
      setLoading(false);
    }
  }, [user, isApprovedReferrer, sortBy, authFetch]);

  useEffect(() => {
    if (isApprovedReferrer) loadInbox();
  }, [isApprovedReferrer, loadInbox]);

  async function handleClaim(requestId: string) {
    setClaimingId(requestId);
    try {
      const res = await authFetch(`/api/v1/referrals/${requestId}/claim`, {
        method: "POST",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Could not claim referral request");
      }
      const updated = data as ReferralRequestOut;
      setRequests((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      pushToast({
        type: "success",
        title: "Request Claimed",
        description: `Submit the referral in your company portal and upload proof below.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Claim Failed",
        description: err instanceof Error ? err.message : "Failed to claim request",
      });
    } finally {
      setClaimingId(null);
    }
  }

  async function handleSubmitProof(requestId: string) {
    const file = proofFiles[requestId];
    if (!file) {
      pushToast({
        type: "error",
        title: "Proof File Required",
        description: "Select a PNG, JPG, or PDF referral confirmation screenshot.",
      });
      return;
    }

    setSubmittingProofId(requestId);
    try {
      const formData = new FormData();
      formData.append("proof_file", file);
      if (proofRefIds[requestId]?.trim()) {
        formData.append("internal_portal_reference_id", proofRefIds[requestId].trim());
      }
      if (proofNotes[requestId]?.trim()) {
        formData.append("referrer_notes", proofNotes[requestId].trim());
      }

      const res = await authFetch(`/api/v1/referrals/${requestId}/submit-proof`, {
        method: "POST",
        body: formData,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Proof submission failed");
      }
      const updated = data as ReferralRequestOut;
      setRequests((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      setProofFiles((prev) => ({ ...prev, [requestId]: null }));
      pushToast({
        type: "success",
        title: "Proof Submitted",
        description: "24h SLA timer paused while Admin verifies your proof.",
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Proof Upload Failed",
        description: err instanceof Error ? err.message : "Upload failed",
      });
    } finally {
      setSubmittingProofId(null);
    }
  }

  if (authLoading) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6 lg:px-8">
        <SkeletonCard rows={3} />
      </div>
    );
  }

  if (!user) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState
          title="Sign in to access Referrer Inbox"
          description="Approved verified referrers can review matched candidates, claim requests, and earn rewards per verified referral."
          icon={<Inbox className="h-8 w-8" />}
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

  if (!isApprovedReferrer) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState
          title="Approved Corporate Referrer Status Required"
          description="Verify your official corporate email via 6-digit OTP to unlock your company's broadcast queue."
          icon={<ShieldCheck className="h-8 w-8" />}
          action={
            <button
              type="button"
              onClick={onNavigateToVerify}
              className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
            >
              Verify Work Email →
            </button>
          }
        />
      </div>
    );
  }

  const companyName = user.referrer_verification?.company_name ?? "Your Company";

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <Card padding="lg" className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-start gap-3">
          <CompanyLogo companyName={companyName} size="lg" />
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-heading text-xl font-extrabold text-slate-950 sm:text-2xl">
                {companyName} Referrer Inbox
              </h1>
              <Badge variant="emerald">
                <BadgeCheck className="h-3.5 w-3.5" />
                Verified Referrer
              </Badge>
            </div>
            <p className="mt-1 text-sm text-slate-500">
              Claim matched candidates, submit referrals in {companyName}&apos;s portal,
              and upload proof to earn per verified referral.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onNavigateToEarnings}
            className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
          >
            Earnings &amp; Payouts →
          </button>
          <button
            type="button"
            onClick={() => setFastTrackOnly((v) => !v)}
            className={`rounded-xl border px-3 py-2 text-xs font-semibold transition ${
              fastTrackOnly
                ? "border-emerald-500 bg-emerald-600 text-white"
                : "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
            }`}
          >
            Fast-Track / Immediate
          </button>
          <select
            value={sortBy}
            onChange={(e) =>
              setSortBy(e.target.value as "match_desc" | "expiring_soon")
            }
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 focus:border-indigo-500 focus:outline-none"
          >
            <option value="match_desc">Highest Match Score</option>
            <option value="expiring_soon">Expiring Soonest</option>
          </select>
          <button
            type="button"
            onClick={loadInbox}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </Card>

      {errorMsg && (
        <div className="flex items-start gap-2 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorMsg}</span>
        </div>
      )}

      {loading ? (
        <SkeletonCard rows={3} />
      ) : requests.filter((r) => !fastTrackOnly || r.candidate?.notice_period === "immediate" || r.candidate?.notice_period === "15_days").length === 0 ? (
        <EmptyState
          title={`No open referral requests for ${companyName} yet`}
          description={`When candidates broadcast escrow-backed referral requests for ${companyName}, they will appear here sorted by match score.`}
        />
      ) : (
        <div className="space-y-4">
          {requests
            .filter((r) => !fastTrackOnly || r.candidate?.notice_period === "immediate" || r.candidate?.notice_period === "15_days")
            .map((req) => {
            const cand = req.candidate;
            const isOpen = req.status === "open_for_referrers";
            const isClaimed = req.status === "claimed_in_progress";
            const isSubmitted = req.status === "referral_submitted";
            const proof = req.proof;
            const needsResubmit =
              proof?.review_status === "rejected_resubmit_required";

            return (
              <Card key={req.id} padding="lg" className="space-y-4">
                <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                  <div className="flex min-w-0 flex-1 items-start gap-4">
                    <MatchScoreRing score={req.match_score} size={74} strokeWidth={7} />
                    <div className="min-w-0 flex-1 space-y-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <CompanyLogo companyName={req.company_name} size="sm" />
                        <Badge variant="neutral">{req.normalized_role}</Badge>
                        {req.ats_verified && (
                          <Badge variant="emerald">
                            ATS 90+ Verified
                          </Badge>
                        )}
                        <Badge variant="indigo" className="font-mono">
                          Earn ₹{req.referrer_payout_inr ?? 70}
                        </Badge>
                        {req.job_source_type === "candidate_submitted" ? (
                          <Badge variant="indigo" className="font-mono text-[11px]">
                            Direct Job Link • ID: {req.external_job_id || "Custom"}
                          </Badge>
                        ) : req.external_job_id ? (
                          <Badge variant="slate" className="font-mono text-[11px]">
                            ID: {req.external_job_id}
                          </Badge>
                        ) : null}
                        {isClaimed && (
                          <Badge variant="amber">
                            <UserCheck className="h-3 w-3" />
                            Claimed — Upload Proof
                          </Badge>
                        )}
                        {isOpen && <Badge variant="indigo">Open in Queue</Badge>}
                        {isSubmitted &&
                          proof?.review_status === "pending_admin_review" && (
                            <Badge variant="indigo">Pending Admin Review</Badge>
                          )}
                        {isSubmitted && proof?.review_status === "approved" && (
                          <Badge variant="emerald">
                            Approved • ₹{req.referrer_payout_inr ?? 70} Scheduled for Saturday
                          </Badge>
                        )}
                        {(req.candidate?.notice_period === "immediate" ||
                          req.candidate?.notice_period === "15_days") && (
                          <Badge variant="emerald">Fast-Track · Immediate Joiner</Badge>
                        )}
                      </div>

                      <h2 className="font-heading text-lg font-bold text-slate-950">
                        {req.job_title}
                      </h2>
                      <p className="text-xs text-slate-500">
                        {req.job_locations.join(" • ")} • Your Net Payout:{" "}
                        <span className="font-mono font-bold text-emerald-700 tabular-nums">
                          ₹{req.referrer_payout_inr ?? 70}
                        </span>
                      </p>
                    </div>
                  </div>

                  {/* Right SLA & Claim Action */}
                  <div className="flex shrink-0 flex-col items-start gap-2.5 lg:items-end">
                    {req.expires_at && (isOpen || isClaimed) && (
                      <div className="inline-flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-amber-900">
                        <Timer className="h-4 w-4 text-amber-600" />
                        <span className="font-mono text-sm font-bold tabular-nums">
                          {formatCountdown(req.expires_at, nowMs)}
                        </span>
                      </div>
                    )}
                    {isClaimed && req.claimed_at && (
                      <div className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-800">
                        <Timer className="h-3 w-3 text-rose-600" />
                        <span>Claim lock:</span>
                        <span className="font-mono tabular-nums">
                          {formatCountdown(
                            new Date(
                              new Date(req.claimed_at).getTime() + 4 * 60 * 60 * 1000
                            ).toISOString(),
                            nowMs
                          )}
                        </span>
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2">
                      {isOpen && (
                        <button
                          type="button"
                          disabled={claimingId === req.id}
                          onClick={() => handleClaim(req.id)}
                          className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-60"
                        >
                          {claimingId === req.id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <CheckCircle2 className="h-3.5 w-3.5" />
                          )}
                          Accept &amp; Claim Request
                        </button>
                      )}
                      <a
                        href={req.job_apply_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        Open Career Posting <ExternalLink className="h-3 w-3" />
                      </a>
                    </div>
                  </div>
                </div>

                {/* Candidate Snapshot */}
                {cand && (
                  <div className="space-y-2.5 rounded-2xl border border-slate-200/80 bg-slate-50 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="text-sm font-bold text-slate-900">
                          {cand.full_name}
                        </div>
                        <div className="text-xs text-slate-600">
                          {cand.headline ?? "Software Engineer"} •{" "}
                          {cand.current_company ?? "—"} •{" "}
                          <span className="font-mono tabular-nums">
                            {cand.total_experience_years} yrs
                          </span>{" "}
                          • {cand.current_location ?? "India"}
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            const bundle = [
                              `Candidate: ${cand.full_name}`,
                              `Email: ${cand.email || "N/A"}`,
                              `Phone: ${cand.phone || "N/A"}`,
                              `LinkedIn: ${cand.linkedin_url || "N/A"}`,
                              `Job ID: ${req.external_job_id || req.job_id} — ${req.job_title}`,
                              `Endorsement Note: ${req.endorsement_pitch || req.candidate_pitch}`,
                            ].join("\n");
                            navigator.clipboard.writeText(bundle);
                            pushToast({
                              type: "success",
                              title: "Full ATS Bundle Copied",
                              description: "Candidate profile, Job ID & Endorsement Note copied to clipboard.",
                            });
                          }}
                          className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1 text-xs font-semibold text-white shadow-2xs transition hover:bg-slate-800"
                        >
                          <Copy className="h-3 w-3" />
                          Copy Full ATS Bundle
                        </button>
                        {cand.email && (
                          <button
                            type="button"
                            onClick={() => {
                              navigator.clipboard.writeText(cand.email || "");
                              pushToast({
                                type: "success",
                                title: "Candidate Email Copied",
                                description: cand.email || "",
                              });
                            }}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                          >
                            <Copy className="h-3 w-3" />
                            Copy Candidate Email
                          </button>
                        )}
                        {cand.linkedin_url && (
                          <a
                            href={cand.linkedin_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                          >
                            LinkedIn <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                        {cand.resume_url && (
                          <a
                            href={apiUrl(cand.resume_url)}
                            target="_blank"
                            rel="noopener noreferrer"
                            download={cand.resume_filename || "resume.pdf"}
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 hover:bg-emerald-100"
                          >
                            <Download className="h-3 w-3" />
                            Download Resume
                          </a>
                        )}
                        {cand.resume_extracted_text && (
                          <button
                            type="button"
                            onClick={() => setResumeModalCandidate(cand)}
                            className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                          >
                            <FileText className="h-3 w-3" />
                            View Resume
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="rounded-xl border border-indigo-200/70 bg-white p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[11px] font-bold tracking-wider text-indigo-800 uppercase">
                          ATS Endorsement Pitch (Copy-Paste Ready)
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            const atsText = req.endorsement_pitch || req.candidate_pitch;
                            navigator.clipboard.writeText(atsText);
                            pushToast({
                              type: "success",
                              title: "Copied Pitch for ATS",
                              description: "Paste directly into your internal referral portal.",
                            });
                          }}
                          className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-700"
                        >
                          <Copy className="h-3 w-3" />
                          Copy Pitch for ATS
                        </button>
                      </div>
                      <p className="mt-1.5 text-xs leading-relaxed text-slate-800">
                        {req.endorsement_pitch || req.candidate_pitch}
                      </p>
                      {req.endorsement_pitch &&
                        req.candidate_pitch &&
                        req.endorsement_pitch.trim() !== req.candidate_pitch.trim() && (
                          <p className="mt-1.5 border-t border-slate-100 pt-1.5 text-[11px] text-slate-500">
                            <span className="font-semibold text-slate-700">Candidate Note:</span>{" "}
                            {req.candidate_pitch}
                          </p>
                        )}
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      {req.matched_skills.map((s) => (
                        <Badge key={`m-${s}`} variant="emerald" className="rounded-md">
                          ✓ {s}
                        </Badge>
                      ))}
                      {cand.skills
                        .filter((s) => !req.matched_skills.includes(s))
                        .slice(0, 6)
                        .map((s) => (
                          <Badge key={`c-${s}`} variant="neutral" className="rounded-md bg-white">
                            {s}
                          </Badge>
                        ))}
                    </div>
                  </div>
                )}

                {/* Inline Drag & Drop Proof Uploader */}
                {isClaimed && (
                  <div className="space-y-3 rounded-2xl border border-indigo-200 bg-indigo-50/50 p-4">
                    <div className="flex items-center gap-2 text-sm font-bold text-indigo-950">
                      <UploadCloud className="h-4 w-4 text-indigo-600" />
                      Upload {companyName} Referral Confirmation Proof
                    </div>

                    {needsResubmit && proof?.rejection_reason && (
                      <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                        <strong>Admin Requested Resubmission:</strong>{" "}
                        {proof.rejection_reason}
                      </div>
                    )}

                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                      <label className="flex cursor-pointer flex-col justify-center rounded-xl border border-dashed border-indigo-300 bg-white px-3 py-2.5 text-xs text-slate-700 hover:border-indigo-500">
                        <span className="font-semibold text-indigo-700">
                          {proofFiles[req.id]?.name ?? "Choose PNG / JPG / PDF *"}
                        </span>
                        <input
                          type="file"
                          accept=".png,.jpg,.jpeg,.pdf"
                          className="hidden"
                          onChange={(e) =>
                            setProofFiles((prev) => ({
                              ...prev,
                              [req.id]: e.target.files?.[0] ?? null,
                            }))
                          }
                        />
                      </label>

                      <input
                        type="text"
                        value={proofRefIds[req.id] ?? ""}
                        onChange={(e) =>
                          setProofRefIds((prev) => ({
                            ...prev,
                            [req.id]: e.target.value,
                          }))
                        }
                        placeholder="Portal Ref ID (optional)"
                        className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
                      />

                      <input
                        type="text"
                        value={proofNotes[req.id] ?? ""}
                        onChange={(e) =>
                          setProofNotes((prev) => ({
                            ...prev,
                            [req.id]: e.target.value,
                          }))
                        }
                        placeholder="Notes (optional)"
                        className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
                      />
                    </div>

                    <div className="flex justify-end">
                      <button
                        type="button"
                        disabled={submittingProofId === req.id}
                        onClick={() => handleSubmitProof(req.id)}
                        className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
                      >
                        {submittingProofId === req.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <UploadCloud className="h-3.5 w-3.5" />
                        )}
                        Submit Referral Proof
                      </button>
                    </div>
                  </div>
                )}

                {isSubmitted && proof && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-700">
                    <span>
                      Submitted {new Date(proof.submitted_at).toLocaleString()}
                      {proof.internal_portal_reference_id && (
                        <>
                          {" "}
                          • Ref:{" "}
                          <span className="font-mono font-semibold">
                            {proof.internal_portal_reference_id}
                          </span>
                        </>
                      )}
                    </span>
                    <a
                      href={proof.proof_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 font-semibold text-indigo-600 hover:underline"
                    >
                      View Proof <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}

      {/* Candidate Resume Slide-over Drawer */}
      <Modal
        open={Boolean(resumeModalCandidate)}
        onClose={() => setResumeModalCandidate(null)}
        variant="drawer"
        title={`${resumeModalCandidate?.full_name ?? ""} — Resume`}
        subtitle={resumeModalCandidate?.resume_filename ?? "resume.pdf"}
      >
        <pre className="rounded-2xl border border-slate-200 bg-slate-50 p-4 font-mono text-xs whitespace-pre-wrap text-slate-700">
          {resumeModalCandidate?.resume_extracted_text}
        </pre>
      </Modal>
    </div>
  );
}
