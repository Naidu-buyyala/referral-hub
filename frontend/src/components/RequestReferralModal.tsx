import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  CreditCard,
  Loader2,
  Lock,
  RefreshCw,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Timer,
  Wallet,
  XCircle,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import {
  APPLE_STANDARD_PRODUCT_ID,
  confirmAppleInAppPurchase,
  confirmRazorpayOrSandboxPayment,
  detectRuntimePlatform,
  payWithWalletCredit,
} from "../services/paymentRouter";
import type {
  CreateOrderResponse,
  GeneratePitchResponse,
  MatchPreviewOut,
  ReferralRequestOut,
} from "../types/job";
import {
  Badge,
  CompanyLogo,
  MatchScoreRing,
  Modal,
  useToast,
} from "./ui";

interface RequestReferralModalProps {
  jobId: string;
  initialPreview?: MatchPreviewOut | null;
  onClose: () => void;
  onSuccessNavigate: () => void;
  onGoToProfile: () => void;
}

type ModalStage = "match_preview" | "checkout" | "confirmed";

export default function RequestReferralModal({
  jobId,
  initialPreview = null,
  onClose,
  onSuccessNavigate,
  onGoToProfile,
}: RequestReferralModalProps) {
  const { user, authFetch, refreshUser } = useAuth();
  const { pushToast } = useToast();
  const runtimePlatform = detectRuntimePlatform();
  const walletBalance = user?.wallet_credits_inr ?? 0;

  const [stage, setStage] = useState<ModalStage>("match_preview");
  const [simulateIosSheet, setSimulateIosSheet] = useState(
    runtimePlatform === "ios"
  );
  const [loadingPreview, setLoadingPreview] = useState(!initialPreview);
  const [preview, setPreview] = useState<MatchPreviewOut | null>(initialPreview);
  const [pitch, setPitch] = useState(initialPreview?.default_pitch || "");
  const [endorsementPitch, setEndorsementPitch] = useState("");
  const [pitchSource, setPitchSource] = useState<"ai" | "template" | null>(null);
  const [pitchStatusNote, setPitchStatusNote] = useState<string | null>(null);
  const [fitKeywords, setFitKeywords] = useState<{
    matched_skills: string[];
    missing_keywords: string[];
  } | null>(null);
  const [generatingPitch, setGeneratingPitch] = useState(false);
  const [order, setOrder] = useState<CreateOrderResponse | null>(null);
  const [confirmedRequest, setConfirmedRequest] = useState<ReferralRequestOut | null>(
    null
  );

  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (initialPreview) {
      setPreview(initialPreview);
      setPitch(initialPreview.default_pitch || "");
      setLoadingPreview(false);
      return;
    }
    let active = true;
    async function loadPreview() {
      setLoadingPreview(true);
      setErrorMsg(null);
      try {
        const res = await authFetch(`/api/v1/referrals/preview-match/${jobId}`);
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data?.detail || "Could not compute match score");
        }
        if (active) {
          const typed = data as MatchPreviewOut;
          setPreview(typed);
          setPitch(typed.default_pitch || "");
        }
      } catch (err) {
        if (active) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to load match score");
        }
      } finally {
        if (active) setLoadingPreview(false);
      }
    }
    loadPreview();
    return () => {
      active = false;
    };
  }, [jobId, initialPreview, authFetch]);

  async function fetchGeneratedPitch(targetJobId: string, regenerate = false) {
    setGeneratingPitch(true);
    setPitchStatusNote(null);
    try {
      const res = await authFetch("/api/v1/referrals/generate-pitch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: targetJobId,
          regenerate,
          previous_pitch: regenerate ? endorsementPitch : null,
        }),
      });
      if (!res.ok) return;
      const data = (await res.json()) as GeneratePitchResponse;
      setEndorsementPitch(data.endorsement_pitch || "");
      setPitchSource(data.source === "ai" ? "ai" : "template");
      setFitKeywords({
        matched_skills: data.matched_skills || [],
        missing_keywords: data.missing_keywords || [],
      });
      if (regenerate) {
        setPitchStatusNote(
          data.source === "ai"
            ? "Fresh AI variation generated"
            : "Fresh ATS template variation applied"
        );
      }
    } catch {
      // non-blocking AI pitch helper
    } finally {
      setGeneratingPitch(false);
    }
  }

  useEffect(() => {
    if (!preview?.job_id) return;
    fetchGeneratedPitch(preview.job_id, false);
  }, [preview?.job_id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleCreateOrder() {
    if (!preview) return;
    setSubmitting(true);
    setErrorMsg(null);
    const effectiveEndorsement = endorsementPitch.trim() || pitch.trim();
    try {
      const res = await authFetch("/api/v1/referrals/create-order", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: preview.job_id,
          candidate_pitch: pitch,
          endorsement_pitch: effectiveEndorsement,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Could not initialize payment order");
      }
      setOrder(data as CreateOrderResponse);
      setStage("checkout");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Order creation failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handlePayWithWallet() {
    if (!preview) return;
    setSubmitting(true);
    setErrorMsg(null);
    const effectiveEndorsement = endorsementPitch.trim() || pitch.trim();
    try {
      const confirmed = await payWithWalletCredit(authFetch, {
        jobId: preview.job_id,
        candidatePitch: pitch,
        endorsementPitch: effectiveEndorsement,
      });
      await refreshUser();
      setConfirmedRequest(confirmed);
      setStage("confirmed");
      pushToast({
        type: "success",
        title: "Paid with ReferHub Wallet Credit",
        description: `₹${preview.fee_amount_inr} redeemed from wallet. 24-hour SLA timer started.`,
      });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Wallet payment failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleConfirmPayment(simulateFailure: boolean) {
    if (!order) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const confirmed = await confirmRazorpayOrSandboxPayment(authFetch, order, {
        simulateFailure,
      });
      await refreshUser();
      setConfirmedRequest(confirmed);
      setStage("confirmed");
      pushToast({
        type: "success",
        title: "Referral Request Broadcast Live",
        description: `₹${order.amount_inr} held in escrow. 24-hour SLA timer started.`,
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : "Payment failed";
      setErrorMsg(message);
      pushToast({
        type: "error",
        title: "Escrow Checkout Cancelled",
        description: message,
      });
      if (simulateFailure) {
        setStage("match_preview");
        setOrder(null);
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleConfirmAppleIap() {
    if (!order) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const confirmed = await confirmAppleInAppPurchase(
        authFetch,
        order.referral_request_id,
        { simulateNativeSheet: runtimePlatform !== "ios" }
      );
      await refreshUser();
      setConfirmedRequest(confirmed);
      setStage("confirmed");
      pushToast({
        type: "success",
        title: "Apple StoreKit 2 Purchase Verified",
        description: "Escrow active. 24-hour SLA timer started.",
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : "Apple IAP failed";
      setErrorMsg(message);
      pushToast({
        type: "error",
        title: "Apple IAP Verification Failed",
        description: message,
      });
    } finally {
      setSubmitting(false);
    }
  }

  const isLowCompletionError =
    errorMsg && errorMsg.toLowerCase().includes("80%");

  return (
    <Modal
      open
      onClose={onClose}
      disableClose={submitting}
      title={preview?.job_title ?? "Request Verified Referral"}
      subtitle={
        preview
          ? `${preview.company_name} • ${preview.locations.join(", ")}`
          : "Evaluating candidate-to-role match score"
      }
    >
      <div className="mb-4 flex items-center gap-2">
        <Badge variant="indigo">
          <Sparkles className="h-3 w-3" />
          {stage === "match_preview"
            ? "Step 1 of 2 • Match Score & Pitch"
            : stage === "checkout"
              ? "Step 2 of 2 • Escrow Checkout"
              : "Broadcast Confirmed"}
        </Badge>
      </div>

      {errorMsg && (
        <div className="mb-4 flex flex-col gap-2 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            <span>{errorMsg}</span>
          </div>
          {isLowCompletionError && (
            <button
              type="button"
              onClick={onGoToProfile}
              className="self-start rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
            >
              Complete Profile to ≥80% →
            </button>
          )}
        </div>
      )}

      {loadingPreview ? (
        <div className="flex flex-col items-center justify-center py-14 text-slate-500">
          <Loader2 className="h-6 w-6 animate-spin text-indigo-600" />
          <p className="mt-2.5 text-sm font-medium">
            Calculating your match score against role requirements...
          </p>
        </div>
      ) : stage === "match_preview" && preview ? (
        <div className="space-y-5">
          {/* Circular Match Score Ring + Summary */}
          <div className="rounded-2xl border border-slate-200 bg-slate-50/80 p-5">
            <div className="flex flex-col items-start gap-4 sm:flex-row sm:items-center">
              <MatchScoreRing score={preview.match_score} size={84} strokeWidth={8} />
              <div className="flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <CompanyLogo companyName={preview.company_name} size="md" />
                  <span className="text-xs font-bold tracking-wider text-slate-500 uppercase">
                    Role Match Breakdown
                  </span>
                </div>
                <p className="mt-1 text-sm font-medium text-slate-800">
                  {preview.summary_reason}
                </p>
              </div>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-3 border-t border-slate-200/80 pt-4 sm:grid-cols-2">
              <div>
                <span className="text-[11px] font-bold tracking-wider text-emerald-700 uppercase">
                  Matched Skills ({preview.matched_skills.length})
                </span>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {preview.matched_skills.length > 0 ? (
                    preview.matched_skills.map((s) => (
                      <Badge key={s} variant="emerald" className="rounded-md">
                        <Check className="h-3 w-3" />
                        {s}
                      </Badge>
                    ))
                  ) : (
                    <span className="text-xs text-slate-400">
                      Add matching skills on your profile to boost score
                    </span>
                  )}
                </div>
              </div>

              <div>
                <span className="text-[11px] font-bold tracking-wider text-amber-700 uppercase">
                  Missing Skills ({preview.missing_skills.length})
                </span>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {preview.missing_skills.length > 0 ? (
                    preview.missing_skills.map((s) => (
                      <Badge key={s} variant="amber" className="rounded-md">
                        {s}
                      </Badge>
                    ))
                  ) : (
                    <span className="text-xs font-medium text-emerald-700">
                      All listed job skills matched!
                    </span>
                  )}
                </div>
              </div>
            </div>
          </div>

          {/* Escrow Trust Box */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex items-center gap-3 rounded-2xl border border-emerald-200 bg-emerald-50/70 p-3.5 text-xs text-emerald-950">
              <ShieldCheck className="h-5 w-5 shrink-0 text-emerald-600" />
              <div>
                <div className="font-bold">
                  <span className="font-mono tabular-nums">
                    {preview.verified_referrers_count}
                  </span>{" "}
                  Verified{" "}
                  {preview.verified_referrers_count === 1 ? "Referrer" : "Referrers"}{" "}
                  at {preview.company_name}
                </div>
                <div className="text-[11px] text-emerald-700">
                  Instant broadcast after escrow hold
                </div>
              </div>
            </div>

            <div className="flex items-center gap-3 rounded-2xl border border-indigo-200 bg-indigo-50/70 p-3.5 text-xs text-indigo-950">
              <Timer className="h-5 w-5 shrink-0 text-indigo-600" />
              <div>
                <div className="font-bold">24-Hour SLA Auto-Refund Guarantee</div>
                <div className="text-[11px] text-indigo-700">
                  Full <span className="font-mono tabular-nums">₹{preview.fee_amount_inr}</span>{" "}
                  refund if unfulfilled in 24h
                </div>
              </div>
            </div>
          </div>

          {/* Editable Referrer Endorsement Note (ATS Ready) */}
          <div className="rounded-2xl border border-indigo-200/80 bg-indigo-50/40 p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <label className="block text-xs font-bold tracking-wider text-indigo-900 uppercase">
                    AI Referrer Endorsement Note (ATS Copy-Ready)
                  </label>
                  {pitchSource && (
                    <Badge
                      variant={pitchSource === "ai" ? "indigo" : "neutral"}
                      className="py-0.5 text-[10px]"
                    >
                      {pitchSource === "ai" ? "AI Tailored" : "Smart Template"}
                    </Badge>
                  )}
                </div>
                <p className="text-[11px] text-indigo-700/80">
                  Written in 3rd-person so your {preview.company_name} referrer can paste it directly into their internal ATS referral form.
                </p>
              </div>
              <button
                type="button"
                disabled={generatingPitch}
                onClick={() => fetchGeneratedPitch(preview.job_id, true)}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-indigo-200 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
              >
                {generatingPitch ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <RefreshCw className="h-3 w-3" />
                )}
                Regenerate
              </button>
            </div>
            {pitchStatusNote && (
              <div className="text-[11px] font-medium text-emerald-700">
                ✓ {pitchStatusNote}
              </div>
            )}
            <textarea
              rows={3}
              value={endorsementPitch}
              onChange={(e) => setEndorsementPitch(e.target.value)}
              placeholder={generatingPitch ? "Generating tailored 3rd-person endorsement note..." : "Write a crisp 2-3 sentence 3rd-person endorsement note..."}
              className="w-full rounded-xl border border-indigo-200 bg-white px-3.5 py-2.5 text-xs leading-relaxed text-slate-900 focus:border-indigo-500 focus:outline-none"
            />
            {fitKeywords && (
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                {fitKeywords.matched_skills.slice(0, 4).map((s) => (
                  <Badge key={`fit-m-${s}`} variant="emerald" className="rounded-md py-0.5 text-[10px]">
                    ✓ {s}
                  </Badge>
                ))}
                {fitKeywords.missing_keywords.slice(0, 2).map((kw) => (
                  <Badge key={`fit-miss-${kw}`} variant="amber" className="rounded-md py-0.5 text-[10px]">
                    + Highlight {kw} in resume
                  </Badge>
                ))}
              </div>
            )}
          </div>

          {/* Editable Pitch */}
          <div>
            <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
              Personal Note to {preview.company_name} Referrer
            </label>
            <textarea
              rows={3}
              value={pitch}
              onChange={(e) => setPitch(e.target.value)}
              placeholder="Explain your strongest projects, metrics, and role alignment (min 10 chars)..."
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div className="space-y-3 border-t border-slate-100 pt-4">
            {walletBalance >= preview.fee_amount_inr && (
              <button
                type="button"
                disabled={submitting || pitch.trim().length < 10}
                onClick={handlePayWithWallet}
                className="flex w-full items-center justify-between gap-2 rounded-xl border border-emerald-400 bg-emerald-600 px-5 py-3.5 text-sm font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-60"
              >
                <span className="inline-flex items-center gap-2">
                  <Wallet className="h-4 w-4 shrink-0" />
                  <span>
                    Pay Instantly Using Wallet Credits (₹{walletBalance} available)
                  </span>
                </span>
                <span className="shrink-0 rounded-md bg-white/20 px-2 py-0.5 font-mono text-xs tabular-nums">
                  ₹0 Due
                </span>
              </button>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <span className="text-xs text-slate-500">Escrow Referral Fee</span>
                <div className="font-mono text-xl font-extrabold text-slate-950 tabular-nums">
                  ₹{preview.fee_amount_inr}
                </div>
              </div>
              <button
                type="button"
                disabled={submitting || pitch.trim().length < 10}
                onClick={handleCreateOrder}
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
              >
                {submitting ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Initializing Escrow...
                  </>
                ) : (
                  <>
                    <CreditCard className="h-4 w-4" />
                    Pay <span className="font-mono tabular-nums">₹{preview.fee_amount_inr}</span>{" "}
                    &amp; Broadcast
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      ) : stage === "checkout" && order ? (
        <div className="space-y-5">
          {runtimePlatform !== "ios" && (
            <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
              <span className="flex items-center gap-1.5 font-medium text-slate-600">
                <Smartphone className="h-3.5 w-3.5 text-slate-500" />
                Gateway Mode ({runtimePlatform.toUpperCase()})
              </span>
              <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
                <button
                  type="button"
                  onClick={() => setSimulateIosSheet(false)}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold ${
                    !simulateIosSheet
                      ? "bg-indigo-600 text-white"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  Razorpay (Web/Android)
                </button>
                <button
                  type="button"
                  onClick={() => setSimulateIosSheet(true)}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold ${
                    simulateIosSheet
                      ? "bg-slate-900 text-white"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  Apple IAP (iOS)
                </button>
              </div>
            </div>
          )}

          {simulateIosSheet ? (
            <div className="space-y-4">
              <div className="rounded-2xl border border-slate-300 bg-slate-950 p-5 text-white">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold tracking-wider text-slate-400 uppercase">
                    App Store • StoreKit 2
                  </span>
                  <span className="rounded-md bg-white/10 px-2 py-0.5 font-mono text-[11px]">
                    {APPLE_STANDARD_PRODUCT_ID}
                  </span>
                </div>
                <div className="mt-4 flex items-baseline justify-between border-t border-white/10 pt-3">
                  <span className="text-sm text-slate-300">
                    ReferHub Verified Referral ({order.company_name})
                  </span>
                  <span className="font-mono text-2xl font-extrabold tabular-nums">
                    ₹{order.amount_inr}
                  </span>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-300">
                  Backed by ReferHub&apos;s 24-hour SLA. If unfulfilled after 24 hours,
                  ₹{order.amount_inr} is instantly credited to your ReferHub Wallet for
                  immediate reuse on any platform.
                </p>
              </div>

              <button
                type="button"
                disabled={submitting}
                onClick={handleConfirmAppleIap}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-3 text-sm font-semibold text-white shadow-xs transition hover:bg-slate-800 disabled:opacity-60"
              >
                {submitting ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                )}
                {runtimePlatform === "ios"
                  ? "Confirm with Apple In-App Purchase"
                  : `Simulate StoreKit 2 Apple IAP (₹${order.amount_inr})`}
              </button>
            </div>
          ) : (
            <>
              <div className="rounded-2xl border border-indigo-200 bg-indigo-50/50 p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <Lock className="h-4 w-4 text-indigo-600" />
                    ReferHub Escrow Checkout (
                    {order.gateway === "razorpay" ? "Razorpay Test" : "Dev Sandbox"})
                  </div>
                  <span className="rounded-md bg-white px-2 py-0.5 font-mono text-xs text-slate-600">
                    {order.gateway_order_id}
                  </span>
                </div>

                <div className="mt-4 flex items-baseline justify-between border-t border-indigo-100 pt-3">
                  <span className="text-sm text-slate-600">
                    Escrow Referral Hold ({order.company_name})
                  </span>
                  <span className="font-mono text-2xl font-extrabold text-slate-950 tabular-nums">
                    ₹{order.amount_inr}
                  </span>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-600">
                  Funds are held safely in escrow for 24 hours. If no verified employee
                  submits your referral proof within 24 hours, your payment is
                  automatically refunded in full.
                </p>
              </div>

              <div className="flex flex-col gap-2.5 sm:flex-row">
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => handleConfirmPayment(false)}
                  className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-3 text-sm font-semibold text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-60"
                >
                  {submitting ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <CheckCircle2 className="h-4 w-4" />
                  )}
                  {order.gateway === "razorpay"
                    ? `Pay ₹${order.amount_inr} via Razorpay`
                    : `Simulate Successful Payment (₹${order.amount_inr})`}
                </button>

                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => handleConfirmPayment(true)}
                  className="flex items-center justify-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-60"
                >
                  <XCircle className="h-4 w-4" />
                  Simulate Failure
                </button>
              </div>
            </>
          )}
        </div>
      ) : stage === "confirmed" && confirmedRequest ? (
        <div className="space-y-5 py-2 text-center">
          <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-emerald-100 text-emerald-600">
            <CheckCircle2 className="h-8 w-8" />
          </div>
          <div>
            <h3 className="font-heading text-lg font-bold text-slate-950">
              Payment Held in Escrow &amp; Broadcast Live!
            </h3>
            <p className="mt-1.5 text-sm text-slate-600">
              Your{" "}
              <span className="font-mono font-bold text-indigo-700 tabular-nums">
                {confirmedRequest.match_score}%
              </span>{" "}
              match request is now live with verified {confirmedRequest.company_name}{" "}
              referrers. Your 24-hour SLA countdown has started.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-left text-xs text-slate-600">
            <div>
              Request ID: <span className="font-mono">{confirmedRequest.id}</span>
            </div>
            <div className="mt-1">
              Escrow:{" "}
              <span className="font-semibold text-emerald-700">
                {confirmedRequest.payment?.escrow_status}
              </span>{" "}
              • Payment ID:{" "}
              <span className="font-mono">
                {confirmedRequest.payment?.gateway_payment_id}
              </span>
            </div>
          </div>
          <div className="flex flex-wrap justify-center gap-3">
            <button
              type="button"
              onClick={onSuccessNavigate}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
            >
              Track in My Referrals
              <ArrowRight className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Continue Browsing
            </button>
          </div>
        </div>
      ) : null}
    </Modal>
  );
}
