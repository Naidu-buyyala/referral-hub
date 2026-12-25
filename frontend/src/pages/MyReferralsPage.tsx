import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  CreditCard,
  Loader2,
  MailCheck,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  Sparkles,
  Timer,
  Wrench,
} from "lucide-react";
import CustomJobRequestModal from "../components/CustomJobRequestModal";
import {
  Badge,
  Card,
  CompanyLogo,
  EmptyState,
  SkeletonCard,
  StatusStepper,
  useToast,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import type { ReferralRequestOut } from "../types/job";

interface MyReferralsPageProps {
  onNavigateToLogin: () => void;
  onNavigateToJobs: () => void;
  onNavigateToProfile?: () => void;
}

function formatCountdownPretty(expiresAt: string | null, nowMs: number): string {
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
  ).padStart(2, "0")}s left`;
}

export default function MyReferralsPage({
  onNavigateToLogin,
  onNavigateToJobs,
  onNavigateToProfile,
}: MyReferralsPageProps) {
  const { user, loading: authLoading, authFetch, refreshUser } = useAuth();
  const { pushToast } = useToast();

  const [requests, setRequests] = useState<ReferralRequestOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [expiringId, setExpiringId] = useState<string | null>(null);
  const [feedbackId, setFeedbackId] = useState<string | null>(null);
  const [issueInputs, setIssueInputs] = useState<Record<string, string>>({});
  const [openIssueFor, setOpenIssueFor] = useState<string | null>(null);
  const [devOpenFor, setDevOpenFor] = useState<Record<string, boolean>>({});
  const [customModalOpen, setCustomModalOpen] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const loadRequests = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await authFetch("/api/v1/referrals/my-requests");
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || "Failed to load referral requests");
      }
      setRequests(await res.json());
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load requests");
    } finally {
      setLoading(false);
    }
  }, [user, authFetch]);

  useEffect(() => {
    if (user) loadRequests();
  }, [user, loadRequests]);

  async function handleSimulateExpire(requestId: string) {
    setExpiringId(requestId);
    try {
      const res = await authFetch(
        `/api/v1/referrals/${requestId}/dev-simulate-expire`,
        { method: "POST" }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to simulate SLA expiry");
      }
      const updated = data as ReferralRequestOut;
      setRequests((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      await refreshUser();
      pushToast({
        type: "info",
        title:
          updated.status === "expired_credited"
            ? "24h SLA Expired • Wallet Credited"
            : "24h SLA Auto-Refund Triggered",
        description:
          updated.status === "expired_credited"
            ? `₹${updated.fee_amount_inr} credited instantly to your ReferHub Wallet.`
            : `Refund ID ${updated.payment?.refund_id ?? ""} issued to candidate.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Simulation Failed",
        description: err instanceof Error ? err.message : "Simulation failed",
      });
    } finally {
      setExpiringId(null);
    }
  }

  async function handleCandidateFeedback(
    requestId: string,
    confirmed: boolean,
    issueNote?: string
  ) {
    setFeedbackId(requestId);
    try {
      const res = await authFetch(
        `/api/v1/referrals/${requestId}/candidate-feedback`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            confirmed_email_received: confirmed,
            issue_note: issueNote || null,
          }),
        }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to submit feedback");
      }
      const updated = data as ReferralRequestOut;
      setRequests((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      setOpenIssueFor(null);
      pushToast({
        type: confirmed ? "success" : "info",
        title: confirmed
          ? "Official Email Receipt Confirmed"
          : "Issue Reported to Admin",
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Feedback Error",
        description: err instanceof Error ? err.message : "Failed to save feedback",
      });
    } finally {
      setFeedbackId(null);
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
          title="Sign in to track My Referrals"
          description="View live 24-hour SLA countdown timers, escrow receipts, and referral proof confirmations."
          icon={<Send className="h-8 w-8" />}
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

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <Card padding="lg" className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-heading text-xl font-extrabold text-slate-950 sm:text-2xl">
            My Referrals &amp; 24h SLA Tracker
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Every request is backed by escrow protection and automatic 24-hour refund.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 self-start sm:self-center">
          <button
            type="button"
            onClick={() => setCustomModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
          >
            <Plus className="h-3.5 w-3.5" />
            Custom Job Request
          </button>
          <button
            type="button"
            onClick={loadRequests}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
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
      ) : requests.length === 0 ? (
        <EmptyState
          title="No referral requests sent yet"
          description="Explore verified India openings, check your match score, and request a referral backed by our 24-hour SLA guarantee."
          action={
            <button
              type="button"
              onClick={onNavigateToJobs}
              className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
            >
              Explore Verified Jobs
            </button>
          }
        />
      ) : (
        <div className="space-y-4">
          {requests.map((req) => {
            const isActiveSla =
              req.status === "open_for_referrers" ||
              req.status === "claimed_in_progress";
            const isRefunded = req.status === "expired_refunded";
            const isCredited = req.status === "expired_credited";
            const isClosedRefund = req.status === "refunded_job_closed";
            const isRefundOrCredited = isRefunded || isCredited || isClosedRefund;
            const reApplyUrl = `/verified-jobs?company_or_role=${encodeURIComponent(
              req.normalized_role || req.company_name
            )}&use_wallet=true`;
            const proof = req.proof;
            const devOpen = Boolean(devOpenFor[req.id]);

            return (
              <Card key={req.id} padding="lg" className="space-y-5">
                {/* Top Row: Company + Escrow + Digital SLA Countdown */}
                <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <CompanyLogo companyName={req.company_name} size="sm" />
                      <span className="text-xs font-bold text-slate-900">
                        {req.company_name}
                      </span>
                      {req.payment && (
                        <Badge
                          variant={
                            req.payment.escrow_status === "refunded_to_candidate"
                              ? "amber"
                              : req.payment.escrow_status === "released_to_payout"
                                ? "indigo"
                                : "emerald"
                          }
                          className="font-mono tabular-nums"
                        >
                          <CreditCard className="h-3 w-3" />₹{req.payment.amount_inr} •{" "}
                          {req.payment.escrow_status === "released_to_payout"
                            ? "Payout Released"
                            : req.payment.escrow_status === "refunded_to_candidate"
                              ? "Refunded"
                              : req.payment.escrow_status.replace(/_/g, " ")}
                        </Badge>
                      )}
                    </div>

                    <h2 className="font-heading text-lg font-bold text-slate-950">
                      {req.job_title}
                    </h2>
                  </div>

                  {/* Digital SLA Countdown Pill */}
                  <div className="flex flex-wrap items-center gap-2.5">
                    {isActiveSla && req.expires_at && (
                      <div className="inline-flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-amber-900">
                        <Timer className="h-4 w-4 text-amber-600" />
                        <span className="font-mono text-sm font-bold tabular-nums">
                          {formatCountdownPretty(req.expires_at, nowMs)}
                        </span>
                      </div>
                    )}

                    {isRefunded && (
                      <Badge variant="amber" className="px-3 py-1.5 font-mono text-xs font-bold tabular-nums">
                        <RotateCcw className="h-3.5 w-3.5" />
                        Refunded ₹{req.fee_amount_inr}
                      </Badge>
                    )}

                    {isCredited && (
                      <Badge variant="indigo" className="px-3 py-1.5 font-mono text-xs font-bold tabular-nums">
                        <RotateCcw className="h-3.5 w-3.5" />
                        Credited ₹{req.fee_amount_inr} to Wallet
                      </Badge>
                    )}

                    {isClosedRefund && (
                      <Badge variant="indigo" className="px-3 py-1.5 font-mono text-xs font-bold tabular-nums">
                        <RotateCcw className="h-3.5 w-3.5" />
                        Role Closed • Credited ₹{req.fee_amount_inr} to Wallet
                      </Badge>
                    )}

                    {isRefundOrCredited && (
                      <a
                        href={reApplyUrl}
                        className="inline-flex items-center gap-1 rounded-xl bg-emerald-600 px-3 py-2 text-xs font-semibold text-white shadow-2xs transition hover:bg-emerald-700"
                      >
                        1-Click Re-Apply Credit to Similar Role →
                      </a>
                    )}

                    <a
                      href={req.job_apply_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      Job Link
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </a>
                  </div>
                </div>

                {/* 4-Step Visual Progress Stepper */}
                <StatusStepper status={req.status} />

                {/* Pitch & Receipt */}
                <div className="rounded-xl border border-slate-100 bg-slate-50 p-3.5 text-xs text-slate-600">
                  <span className="font-semibold text-slate-800">Your Pitch:</span>{" "}
                  {req.candidate_pitch}
                  {req.payment && (
                    <div className="mt-2 flex flex-wrap gap-3 font-mono text-[11px] text-slate-400">
                      <span>Order: {req.payment.gateway_order_id}</span>
                      {req.payment.gateway_payment_id && (
                        <span>Payment: {req.payment.gateway_payment_id}</span>
                      )}
                      {req.payment.refund_id && (
                        <span className="font-semibold text-amber-700">
                          Refund: {req.payment.refund_id}
                        </span>
                      )}
                    </div>
                  )}
                </div>

                {/* Celebratory Verified Referral Card when submitted */}
                {req.status === "referral_submitted" && proof ? (
                  <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-sm font-bold text-emerald-950">
                        <Sparkles className="h-4 w-4 text-emerald-600" />
                        Referral Submitted!
                        {req.claimed_referrer && (
                          <span className="font-medium text-emerald-800">
                            by {req.claimed_referrer.full_name}
                            {req.claimed_referrer.department_or_title
                              ? ` (${req.claimed_referrer.department_or_title})`
                              : ""}
                          </span>
                        )}
                      </div>
                      <Badge
                        variant={proof.review_status === "approved" ? "emerald" : "indigo"}
                      >
                        {proof.review_status === "approved"
                          ? "Admin Verified"
                          : "Awaiting Admin Proof Review"}
                      </Badge>
                    </div>

                    <div className="text-xs text-emerald-900/80">
                      Submitted {new Date(proof.submitted_at).toLocaleString()}
                      {proof.internal_portal_reference_id && (
                        <>
                          {" "}
                          • Internal Ref:{" "}
                          <span className="font-mono font-semibold">
                            {proof.internal_portal_reference_id}
                          </span>
                        </>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2.5">
                      {proof.candidate_confirmed ? (
                        <Badge variant="emerald" className="px-3 py-1.5 text-xs font-semibold">
                          <MailCheck className="h-4 w-4" />
                          Confirmed: Official Company Email Received
                        </Badge>
                      ) : (
                        <button
                          type="button"
                          disabled={feedbackId === req.id}
                          onClick={() => handleCandidateFeedback(req.id, true)}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-60"
                        >
                          {feedbackId === req.id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <MailCheck className="h-3.5 w-3.5" />
                          )}
                          Confirm Official Company Email Received
                        </button>
                      )}

                      <button
                        type="button"
                        onClick={() =>
                          setOpenIssueFor(openIssueFor === req.id ? null : req.id)
                        }
                        className="inline-flex items-center gap-1 rounded-xl border border-rose-200 bg-white px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                      >
                        <AlertTriangle className="h-3.5 w-3.5" />
                        Report Issue
                      </button>
                    </div>

                    {proof.candidate_issue_note && (
                      <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                        <strong>Reported Issue:</strong> {proof.candidate_issue_note}
                      </div>
                    )}

                    {openIssueFor === req.id && (
                      <div className="flex flex-col gap-2 sm:flex-row">
                        <input
                          type="text"
                          value={issueInputs[req.id] ?? ""}
                          onChange={(e) =>
                            setIssueInputs((prev) => ({
                              ...prev,
                              [req.id]: e.target.value,
                            }))
                          }
                          placeholder="Describe issue (e.g. no confirmation email received yet)..."
                          className="flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-rose-500 focus:outline-none"
                        />
                        <button
                          type="button"
                          disabled={
                            feedbackId === req.id || !(issueInputs[req.id] ?? "").trim()
                          }
                          onClick={() =>
                            handleCandidateFeedback(
                              req.id,
                              false,
                              issueInputs[req.id]?.trim()
                            )
                          }
                          className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-60"
                        >
                          Submit Issue
                        </button>
                      </div>
                    )}
                  </div>
                ) : req.claimed_referrer ? (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-medium text-indigo-900">
                    <span className="inline-flex items-center gap-2">
                      <ShieldCheck className="h-4 w-4 text-indigo-600" />
                      Claimed by <strong>{req.claimed_referrer.full_name}</strong>
                      {req.claimed_referrer.department_or_title && (
                        <> ({req.claimed_referrer.department_or_title})</>
                      )}
                    </span>
                    {req.status === "claimed_in_progress" && req.claimed_at && (
                      <span className="inline-flex items-center gap-1.5 rounded-lg bg-white/80 px-2.5 py-1 text-[11px] font-semibold text-indigo-800">
                        <Timer className="h-3 w-3 text-amber-600" />
                        <span className="font-mono tabular-nums">
                          {formatCountdownPretty(
                            new Date(
                              new Date(req.claimed_at).getTime() + 4 * 60 * 60 * 1000
                            ).toISOString(),
                            nowMs
                          )}
                        </span>
                        <span className="text-slate-500">
                          left before auto-reopening
                        </span>
                      </span>
                    )}
                  </div>
                ) : req.status === "open_for_referrers" ? (
                  <p className="text-xs text-slate-400">
                    Referrer identities stay anonymized until an approved{" "}
                    {req.company_name} employee claims your request.
                  </p>
                ) : null}

                {/* Subtle Collapsible Developer Test Controls */}
                {isActiveSla && (
                  <div className="border-t border-slate-100 pt-3">
                    <button
                      type="button"
                      onClick={() =>
                        setDevOpenFor((prev) => ({ ...prev, [req.id]: !devOpen }))
                      }
                      className="inline-flex items-center gap-1.5 text-[11px] font-medium text-slate-400 hover:text-slate-600"
                    >
                      <Wrench className="h-3 w-3" />
                      Developer Test Controls
                      {devOpen ? (
                        <ChevronUp className="h-3 w-3" />
                      ) : (
                        <ChevronDown className="h-3 w-3" />
                      )}
                    </button>

                    {devOpen && (
                      <div className="mt-2 flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5">
                        <span className="text-xs text-slate-500">
                          Fast-forward past 24h SLA deadline to verify automatic escrow
                          refund.
                        </span>
                        <button
                          type="button"
                          disabled={expiringId === req.id}
                          onClick={() => handleSimulateExpire(req.id)}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-60"
                        >
                          {expiringId === req.id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <RotateCcw className="h-3.5 w-3.5" />
                          )}
                          Simulate 24h Expiry
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}

      {customModalOpen && (
        <CustomJobRequestModal
          onClose={() => setCustomModalOpen(false)}
          onSuccessNavigate={() => {
            setCustomModalOpen(false);
            loadRequests();
          }}
          onGoToProfile={() => {
            setCustomModalOpen(false);
            if (onNavigateToProfile) {
              onNavigateToProfile();
            } else {
              onNavigateToJobs();
            }
          }}
          onGoToLogin={() => {
            setCustomModalOpen(false);
            onNavigateToLogin();
          }}
        />
      )}
    </div>
  );
}
