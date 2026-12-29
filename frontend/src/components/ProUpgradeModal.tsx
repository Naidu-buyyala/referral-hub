import { useState } from "react";
import { CheckCircle2, Loader2, Sparkles, X } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useToast } from "./ui";

interface ProUpgradeModalProps {
  open: boolean;
  onClose: () => void;
  onUpgraded?: () => void;
  teaserScore?: number | null;
  missingCount?: number | null;
}

export default function ProUpgradeModal({
  open,
  onClose,
  onUpgraded,
  teaserScore,
  missingCount,
}: ProUpgradeModalProps) {
  const { authFetch } = useAuth();
  const { pushToast } = useToast();
  const [upgrading, setUpgrading] = useState(false);

  if (!open) return null;

  async function handleUpgrade() {
    setUpgrading(true);
    try {
      const orderRes = await authFetch("/api/v1/subscriptions/create-order", {
        method: "POST",
      });
      if (!orderRes.ok) {
        const err = await orderRes.json().catch(() => ({}));
        throw new Error(err?.detail || "Could not create Pro order");
      }
      const order = await orderRes.json();

      const verifyRes = await authFetch("/api/v1/subscriptions/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          payment_order_id: order.order_id,
          payment_id: `pay_sandbox_${Date.now()}`,
        }),
      });
      if (!verifyRes.ok) {
        const err = await verifyRes.json().catch(() => ({}));
        throw new Error(err?.detail || "Could not verify Pro subscription");
      }

      pushToast({
        type: "success",
        title: "ReferHub Pro Activated!",
        description: "Unlocked Resume Tailor, ATS PDF Export, and Interview Prep for 30 days.",
      });
      onUpgraded?.();
      onClose();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Upgrade Failed",
        description: err instanceof Error ? err.message : "Could not upgrade to Pro.",
      });
    } finally {
      setUpgrading(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs">
      <div className="relative w-full max-w-md rounded-2xl border border-indigo-200 bg-white p-6 shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="absolute right-4 top-4 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="flex items-center gap-2 text-indigo-600">
          <Sparkles className="h-5 w-5" />
          <span className="text-xs font-bold uppercase tracking-wider">
            30-Day Job Hunt Pass
          </span>
        </div>

        <h2 className="mt-2 font-heading text-xl font-extrabold text-slate-950">
          Unlock ATS 90+ Resume Tailor &amp; Prep
        </h2>
        {typeof teaserScore === "number" && (
          <p className="mt-1 text-xs font-medium text-amber-700">
            Current Shortlist Score: {teaserScore}%
            {typeof missingCount === "number"
              ? ` · ${missingCount} missing keywords`
              : ""}
          </p>
        )}

        <div className="mt-4 rounded-xl border border-indigo-100 bg-indigo-50/70 p-4">
          <div className="flex flex-wrap items-baseline gap-1.5">
            <span className="font-heading text-3xl font-extrabold text-slate-950">
              ₹49
            </span>
            <span className="text-sm font-semibold text-slate-700">
              30-Day Job Hunt Pass
            </span>
          </div>
          <p className="mt-1 text-xs font-semibold text-emerald-700">
            One-Time UPI Payment · No Auto-Renew
          </p>
          <p className="mt-1 text-xs text-slate-600">
            Or invite a friend — get <strong>+30 days free</strong> when they complete their first referral.
          </p>
        </div>

        <ul className="mt-4 space-y-2.5 text-xs text-slate-700">
          {[
            "Full shortlist score breakdown, missing keywords & skill gaps",
            "Grounded job-specific Resume Tailor (hit 90–95+ ATS score)",
            "1-click single-column ATS-safe PDF export",
            "5 likely interview Q&A, 60-sec intro, project & CTC scripts",
            "ATS 90+ Verified badge sent to company referrers",
          ].map((perk) => (
            <li key={perk} className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
              <span>{perk}</span>
            </li>
          ))}
        </ul>

        <div className="mt-6 flex items-center justify-end gap-2.5">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50"
          >
            Maybe Later
          </button>
          <button
            type="button"
            onClick={handleUpgrade}
            disabled={upgrading}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
          >
            {upgrading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            {upgrading ? "Activating..." : "Upgrade to Pro — ₹49/mo"}
          </button>
        </div>
      </div>
    </div>
  );
}
