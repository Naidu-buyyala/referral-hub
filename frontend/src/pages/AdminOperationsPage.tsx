import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CalendarCheck,
  CheckCircle2,
  ExternalLink,
  FileCheck2,
  IndianRupee,
  Loader2,
  MailCheck,
  Maximize2,
  RefreshCw,
  ShieldCheck,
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
import type {
  AdminPayoutBatchSummary,
  AdminProofActionResponse,
  AdminProofQueueItem,
  SettleBatchResponse,
} from "../types/job";

interface AdminOperationsPageProps {
  onNavigateToLogin: () => void;
  onNavigateToIngest: () => void;
}

type AdminTab = "proofs" | "payouts";

export default function AdminOperationsPage({
  onNavigateToLogin,
  onNavigateToIngest,
}: AdminOperationsPageProps) {
  const { user, loading: authLoading, authFetch } = useAuth();
  const { pushToast } = useToast();

  const [activeTab, setActiveTab] = useState<AdminTab>("proofs");
  const [statusFilter, setStatusFilter] = useState<string>("pending_admin_review");
  const [proofs, setProofs] = useState<AdminProofQueueItem[]>([]);
  const [loadingProofs, setLoadingProofs] = useState(false);
  const [actingProofId, setActingProofId] = useState<string | null>(null);
  const [rejectInputs, setRejectInputs] = useState<Record<string, string>>({});
  const [rejectOpenFor, setRejectOpenFor] = useState<string | null>(null);
  const [lightboxItem, setLightboxItem] = useState<AdminProofQueueItem | null>(null);

  const [batches, setBatches] = useState<AdminPayoutBatchSummary[]>([]);
  const [loadingBatches, setLoadingBatches] = useState(false);
  const [settlingDate, setSettlingDate] = useState<string | null>(null);

  const loadProofs = useCallback(async () => {
    if (!user) return;
    setLoadingProofs(true);
    try {
      const res = await authFetch(`/api/v1/admin/proofs?status=${statusFilter}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to load proof queue");
      }
      setProofs(data as AdminProofQueueItem[]);
    } catch (err) {
      pushToast({
        type: "error",
        title: "Failed to Load Proofs",
        description: err instanceof Error ? err.message : "Error loading proofs",
      });
    } finally {
      setLoadingProofs(false);
    }
  }, [user, statusFilter, authFetch, pushToast]);

  const loadBatches = useCallback(async () => {
    if (!user) return;
    setLoadingBatches(true);
    try {
      const res = await authFetch("/api/v1/admin/payouts/batches");
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to load payout batches");
      }
      setBatches(data as AdminPayoutBatchSummary[]);
    } catch (err) {
      pushToast({
        type: "error",
        title: "Failed to Load Batches",
        description: err instanceof Error ? err.message : "Error loading batches",
      });
    } finally {
      setLoadingBatches(false);
    }
  }, [user, authFetch, pushToast]);

  useEffect(() => {
    if (!user) return;
    loadProofs();
    loadBatches();
  }, [user, loadProofs, loadBatches]);

  async function handleApproveProof(proofId: string) {
    setActingProofId(proofId);
    try {
      const res = await authFetch(`/api/v1/admin/proofs/${proofId}/approve`, {
        method: "POST",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to approve proof");
      }
      const typed = data as AdminProofActionResponse;
      pushToast({
        type: "success",
        title: "Escrow Released & Payout Scheduled",
        description: typed.message,
      });
      await Promise.all([loadProofs(), loadBatches()]);
    } catch (err) {
      pushToast({
        type: "error",
        title: "Approval Failed",
        description: err instanceof Error ? err.message : "Approval failed",
      });
    } finally {
      setActingProofId(null);
    }
  }

  async function handleRejectProof(proofId: string) {
    const reason = (rejectInputs[proofId] ?? "").trim();
    if (reason.length < 5) {
      pushToast({
        type: "error",
        title: "Rejection Reason Required",
        description: "Enter at least 5 characters explaining what to fix.",
      });
      return;
    }
    setActingProofId(proofId);
    try {
      const res = await authFetch(`/api/v1/admin/proofs/${proofId}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rejection_reason: reason }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Rejection failed");
      }
      const typed = data as AdminProofActionResponse;
      pushToast({
        type: "info",
        title: "Proof Rejected",
        description: typed.message,
      });
      setRejectOpenFor(null);
      await loadProofs();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Rejection Error",
        description: err instanceof Error ? err.message : "Rejection failed",
      });
    } finally {
      setActingProofId(null);
    }
  }

  async function handleSettleBatch(saturdayDate: string) {
    setSettlingDate(saturdayDate);
    try {
      const res = await authFetch("/api/v1/admin/payouts/settle-batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ payout_batch_saturday: saturdayDate }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Batch settlement failed");
      }
      const typed = data as SettleBatchResponse;
      pushToast({
        type: "success",
        title: "Saturday Payout Batch Settled",
        description: `${typed.message} (${typed.utr_references.join(", ")})`,
      });
      await loadBatches();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Settlement Failed",
        description: err instanceof Error ? err.message : "Batch settlement failed",
      });
    } finally {
      setSettlingDate(null);
    }
  }

  if (authLoading) {
    return (
      <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <SkeletonCard rows={3} />
      </div>
    );
  }

  if (!user) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState
          title="Admin Sign-In Required"
          description="Sign in with an admin account to review referral proofs and settle Saturday payout batches."
          icon={<ShieldCheck className="h-8 w-8" />}
          action={
            <button
              type="button"
              onClick={onNavigateToLogin}
              className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
            >
              Sign In
            </button>
          }
        />
      </div>
    );
  }

  const totalGrossVolume = batches.reduce((s, b) => s + b.total_gross_inr, 0);
  const totalPlatformRev = batches.reduce(
    (s, b) => s + b.total_platform_revenue_inr,
    0
  );
  const totalPendingNet = batches
    .filter((b) => b.scheduled_count > 0)
    .reduce((s, b) => s + b.total_net_payout_inr, 0);

  return (
    <div className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      {/* Executive Header */}
      <Card padding="lg" className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-heading text-xl font-extrabold text-slate-950 sm:text-2xl">
            Admin Operations Console
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Verify referral confirmation proofs, release escrow, and settle weekly
            Saturday UPI batches.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={onNavigateToIngest}
            className="rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Admin Sync Console →
          </button>
          <button
            type="button"
            onClick={() => {
              loadProofs();
              loadBatches();
            }}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </Card>

      {/* Executive KPI Stat Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Card padding="lg">
          <div className="flex items-center justify-between text-xs font-bold tracking-wider text-slate-500 uppercase">
            <span>Gross Escrow Settled</span>
            <IndianRupee className="h-4 w-4 text-slate-400" />
          </div>
          <div className="mt-2 font-mono text-2xl font-extrabold text-slate-950 tabular-nums">
            ₹{totalGrossVolume.toLocaleString()}
          </div>
        </Card>

        <Card padding="lg" className="border-indigo-200/80">
          <div className="flex items-center justify-between text-xs font-bold tracking-wider text-indigo-700 uppercase">
            <span>Platform Revenue Retained</span>
            <ShieldCheck className="h-4 w-4" />
          </div>
          <div className="mt-2 font-mono text-2xl font-extrabold text-indigo-700 tabular-nums">
            ₹{totalPlatformRev.toLocaleString()}
          </div>
        </Card>

        <Card padding="lg" className="border-emerald-200/80">
          <div className="flex items-center justify-between text-xs font-bold tracking-wider text-emerald-700 uppercase">
            <span>Pending Saturday Payouts</span>
            <CalendarCheck className="h-4 w-4" />
          </div>
          <div className="mt-2 font-mono text-2xl font-extrabold text-emerald-700 tabular-nums">
            ₹{totalPendingNet.toLocaleString()}
          </div>
        </Card>
      </div>

      {/* Tabs & Status Filter */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-2xs">
          <button
            type="button"
            onClick={() => setActiveTab("proofs")}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "proofs"
                ? "bg-slate-900 text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <FileCheck2 className="h-4 w-4" />
            Proof Verification Queue
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("payouts")}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition sm:text-sm ${
              activeTab === "payouts"
                ? "bg-slate-900 text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <CalendarCheck className="h-4 w-4" />
            Weekly Saturday Payouts
          </button>
        </div>

        {activeTab === "proofs" && (
          <div className="flex flex-wrap gap-1.5">
            {[
              { id: "pending_admin_review", label: "Pending Review" },
              { id: "approved", label: "Approved" },
              { id: "rejected_resubmit_required", label: "Rejected" },
              { id: "all", label: "All" },
            ].map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setStatusFilter(f.id)}
                className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  statusFilter === f.id
                    ? "bg-indigo-600 text-white"
                    : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Tab 1: Proof Queue */}
      {activeTab === "proofs" && (
        <div className="space-y-4">
          {loadingProofs ? (
            <SkeletonCard rows={2} />
          ) : proofs.length === 0 ? (
            <EmptyState
              title="No proofs in this queue"
              description={`There are currently no referral proofs matching "${statusFilter}".`}
            />
          ) : (
            proofs.map((item) => {
              const isPdf = item.proof_filename.toLowerCase().endsWith(".pdf");
              const isPending = item.review_status === "pending_admin_review";

              return (
                <Card
                  key={item.id}
                  padding="lg"
                  className="grid grid-cols-1 gap-6 lg:grid-cols-12"
                >
                  <div className="space-y-4 lg:col-span-7">
                    <div className="flex flex-wrap items-center gap-2">
                      <CompanyLogo companyName={item.company_name} size="sm" />
                      <span className="text-xs font-bold text-slate-900">
                        {item.company_name}
                      </span>
                      <Badge
                        variant={
                          item.review_status === "approved"
                            ? "emerald"
                            : item.review_status === "rejected_resubmit_required"
                              ? "rose"
                              : "amber"
                        }
                      >
                        {item.review_status}
                      </Badge>
                      <Badge variant="neutral" className="font-mono tabular-nums">
                        ₹{item.fee_amount_inr} ({item.escrow_status})
                      </Badge>
                    </div>

                    <div>
                      <h2 className="font-heading text-lg font-bold text-slate-950">
                        {item.job_title}
                      </h2>
                      <p className="text-xs text-slate-500">
                        Submitted {new Date(item.submitted_at).toLocaleString()}
                      </p>
                    </div>

                    <div className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200/80 bg-slate-50 p-4 text-xs sm:grid-cols-2">
                      <div>
                        <span className="font-bold text-slate-400 uppercase">
                          Candidate
                        </span>
                        <p className="mt-1 font-bold text-slate-900">
                          {item.candidate_name}
                        </p>
                        <p className="text-slate-600">{item.candidate_email}</p>
                      </div>
                      <div>
                        <span className="font-bold text-slate-400 uppercase">
                          Verified Referrer
                        </span>
                        <p className="mt-1 font-bold text-slate-900">
                          {item.referrer_name}{" "}
                          {item.referrer_title ? `(${item.referrer_title})` : ""}
                        </p>
                        <p className="font-mono text-slate-600">
                          {item.referrer_work_email}
                        </p>
                        {item.referrer_upi_id && (
                          <p className="mt-0.5 font-mono text-emerald-700">
                            UPI: {item.referrer_upi_id}
                          </p>
                        )}
                      </div>
                    </div>

                    <div className="space-y-1 text-xs text-slate-700">
                      {item.internal_portal_reference_id && (
                        <div>
                          <strong>Portal Ref ID:</strong>{" "}
                          <span className="font-mono">
                            {item.internal_portal_reference_id}
                          </span>
                        </div>
                      )}
                      {item.referrer_notes && (
                        <div>
                          <strong>Notes:</strong> {item.referrer_notes}
                        </div>
                      )}
                    </div>

                    <div className="flex flex-wrap gap-2">
                      {item.candidate_confirmed && (
                        <Badge variant="emerald">
                          <MailCheck className="h-3.5 w-3.5" />
                          Candidate Confirmed Official Email
                        </Badge>
                      )}
                      {item.candidate_issue_note && (
                        <Badge variant="rose">
                          <AlertTriangle className="h-3.5 w-3.5" />
                          Issue: {item.candidate_issue_note}
                        </Badge>
                      )}
                    </div>

                    {item.rejection_reason && (
                      <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                        <strong>Rejection Reason:</strong> {item.rejection_reason}
                      </div>
                    )}

                    {isPending && (
                      <div className="space-y-3 border-t border-slate-100 pt-4">
                        <div className="flex flex-wrap gap-2.5">
                          <button
                            type="button"
                            disabled={actingProofId === item.id}
                            onClick={() => handleApproveProof(item.id)}
                            className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-60"
                          >
                            {actingProofId === item.id ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <CheckCircle2 className="h-3.5 w-3.5" />
                            )}
                            Approve &amp; Release Escrow (₹
                            {Math.max(0, item.fee_amount_inr - 100)})
                          </button>

                          <button
                            type="button"
                            disabled={actingProofId === item.id}
                            onClick={() =>
                              setRejectOpenFor(
                                rejectOpenFor === item.id ? null : item.id
                              )
                            }
                            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                          >
                            <XCircle className="h-3.5 w-3.5" />
                            Reject
                          </button>
                        </div>

                        {rejectOpenFor === item.id && (
                          <div className="flex flex-col gap-2 sm:flex-row">
                            <input
                              type="text"
                              value={rejectInputs[item.id] ?? ""}
                              onChange={(e) =>
                                setRejectInputs((prev) => ({
                                  ...prev,
                                  [item.id]: e.target.value,
                                }))
                              }
                              placeholder="Explain why proof was rejected..."
                              className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 focus:border-rose-500 focus:bg-white focus:outline-none"
                            />
                            <button
                              type="button"
                              disabled={actingProofId === item.id}
                              onClick={() => handleRejectProof(item.id)}
                              className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700"
                            >
                              Confirm Reject
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Right Lightbox Proof Preview */}
                  <div className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-slate-50 p-3.5 lg:col-span-5">
                    <div className="mb-2 flex items-center justify-between text-xs">
                      <span className="truncate font-semibold text-slate-600">
                        {item.proof_filename}
                      </span>
                      <div className="flex items-center gap-2">
                        {!isPdf && (
                          <button
                            type="button"
                            onClick={() => setLightboxItem(item)}
                            className="inline-flex items-center gap-1 font-semibold text-slate-600 hover:text-slate-900"
                          >
                            <Maximize2 className="h-3 w-3" />
                            Zoom
                          </button>
                        )}
                        <a
                          href={item.proof_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-semibold text-indigo-600 hover:underline"
                        >
                          Open <ExternalLink className="h-3 w-3" />
                        </a>
                      </div>
                    </div>

                    {isPdf ? (
                      <iframe
                        src={item.proof_url}
                        title={item.proof_filename}
                        className="h-64 w-full rounded-xl border border-slate-200 bg-white"
                      />
                    ) : (
                      <img
                        src={item.proof_url}
                        alt={`Proof for ${item.job_title}`}
                        onClick={() => setLightboxItem(item)}
                        className="max-h-64 w-full cursor-zoom-in rounded-xl border border-slate-200 bg-white object-contain"
                      />
                    )}
                  </div>
                </Card>
              );
            })
          )}
        </div>
      )}

      {/* Tab 2: Weekly Saturday Payout Batches */}
      {activeTab === "payouts" && (
        <div className="space-y-4">
          {loadingBatches ? (
            <SkeletonCard rows={2} />
          ) : batches.length === 0 ? (
            <EmptyState
              title="No Saturday payout batches yet"
              description="Approve a referral proof in the verification queue to schedule payouts for the upcoming Saturday."
            />
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {batches.map((b) => (
                <Card key={b.payout_batch_saturday} padding="lg" className="space-y-4">
                  <div className="flex items-center justify-between">
                    <div>
                      <span className="text-[11px] font-bold tracking-wider text-slate-400 uppercase">
                        Saturday Batch
                      </span>
                      <h3 className="font-mono text-lg font-extrabold text-slate-950">
                        {b.payout_batch_saturday}
                      </h3>
                    </div>
                    <Badge
                      variant={
                        b.batch_status === "settled"
                          ? "emerald"
                          : b.batch_status === "partially_settled"
                            ? "amber"
                            : "indigo"
                      }
                    >
                      {b.batch_status === "settled"
                        ? "Settled"
                        : b.batch_status === "partially_settled"
                          ? "Partially Settled"
                          : "Pending Settlement"}
                    </Badge>
                  </div>

                  <div className="grid grid-cols-3 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-center">
                    <div>
                      <div className="text-[11px] text-slate-500">Gross</div>
                      <div className="font-mono text-sm font-bold text-slate-900 tabular-nums">
                        ₹{b.total_gross_inr.toLocaleString()}
                      </div>
                    </div>
                    <div>
                      <div className="text-[11px] text-slate-500">Platform</div>
                      <div className="font-mono text-sm font-bold text-indigo-700 tabular-nums">
                        ₹{b.total_platform_revenue_inr.toLocaleString()}
                      </div>
                    </div>
                    <div>
                      <div className="text-[11px] text-slate-500">Net Payout</div>
                      <div className="font-mono text-sm font-bold text-emerald-700 tabular-nums">
                        ₹{b.total_net_payout_inr.toLocaleString()}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span className="tabular-nums">
                      {b.referrers_count} referrers • {b.entries_count} referrals (
                      {b.scheduled_count} pending)
                    </span>
                    {b.scheduled_count > 0 ? (
                      <button
                        type="button"
                        disabled={settlingDate === b.payout_batch_saturday}
                        onClick={() => handleSettleBatch(b.payout_batch_saturday)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
                      >
                        {settlingDate === b.payout_batch_saturday ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <CalendarCheck className="h-3.5 w-3.5" />
                        )}
                        Settle Saturday Batch
                      </button>
                    ) : (
                      <span className="font-semibold text-emerald-700">
                        All Paid Out ✓
                      </span>
                    )}
                  </div>
                </Card>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Lightbox Modal for Proof Image */}
      <Modal
        open={Boolean(lightboxItem)}
        onClose={() => setLightboxItem(null)}
        maxWidthClass="max-w-4xl"
        title={lightboxItem?.job_title}
        subtitle={
          lightboxItem
            ? `${lightboxItem.company_name} • ${lightboxItem.proof_filename}`
            : undefined
        }
      >
        {lightboxItem && (
          <img
            src={lightboxItem.proof_url}
            alt={lightboxItem.proof_filename}
            className="max-h-[72vh] w-full rounded-xl border border-slate-200 bg-slate-50 object-contain"
          />
        )}
      </Modal>
    </div>
  );
}
