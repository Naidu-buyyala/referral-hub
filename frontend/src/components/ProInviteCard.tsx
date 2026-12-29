import { useCallback, useEffect, useState } from "react";
import { Check, Copy, Gift, Sparkles } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { Badge, Card, useToast } from "./ui";
import ProUpgradeModal from "./ProUpgradeModal";

interface SubscriptionInfo {
  is_pro: boolean;
  plan: string;
  amount_inr: number;
  current_period_end: string | null;
  invite_code: string;
  invited_friends_count: number;
  free_months_earned: number;
}

export default function ProInviteCard() {
  const { authFetch, user } = useAuth();
  const { pushToast } = useToast();
  const [info, setInfo] = useState<SubscriptionInfo | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    if (!user) return;
    try {
      const res = await authFetch("/api/v1/subscriptions/me");
      if (res.ok) {
        setInfo(await res.json());
      }
    } catch {
      // ignore
    }
  }, [authFetch, user]);

  useEffect(() => {
    load();
  }, [load]);

  if (!user || !info) return null;

  const inviteUrl = `${window.location.origin}/register?invite=${encodeURIComponent(info.invite_code)}`;

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(inviteUrl);
      setCopied(true);
      pushToast({
        type: "success",
        title: "Invite Link Copied",
        description: "Share with friends to earn free months of Pro.",
      });
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      pushToast({ type: "error", title: "Could not copy link" });
    }
  }

  return (
    <>
      <Card
        padding="lg"
        className="flex flex-col gap-4 border-indigo-200/80 bg-gradient-to-br from-indigo-50/70 via-white to-emerald-50/50 sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <Sparkles className="h-4 w-4 text-indigo-600" />
            <h3 className="font-heading text-sm font-extrabold text-slate-950">
              ReferHub Pro &amp; Invite Loop
            </h3>
            {info.is_pro ? (
              <Badge variant="emerald">
                30-Day Pass Active
                {info.current_period_end
                  ? ` · expires ${new Date(info.current_period_end).toLocaleDateString()} (no auto-renew)`
                  : ""}
              </Badge>
            ) : (
              <Badge variant="indigo">₹49 · 30-Day Pass (No Auto-Renew)</Badge>
            )}
          </div>
          <p className="text-xs text-slate-600">
            <Gift className="mr-1 inline h-3.5 w-3.5 text-emerald-600" />
            Invite a friend → Get <strong>1 month of Pro free</strong> when they complete their first referral.
            {info.invited_friends_count > 0 && (
              <span className="ml-1 font-semibold text-slate-800">
                ({info.invited_friends_count} invited · {info.free_months_earned} free month{info.free_months_earned === 1 ? "" : "s"} earned)
              </span>
            )}
          </p>
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <code className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-mono text-[11px] text-slate-700">
              {inviteUrl}
            </code>
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
              {copied ? "Copied" : "Copy Link"}
            </button>
          </div>
        </div>

        {!info.is_pro && (
          <button
            type="button"
            onClick={() => setModalOpen(true)}
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
          >
            <Sparkles className="h-3.5 w-3.5" />
            Get 30-Day Pass — ₹49 (One-Time)
          </button>
        )}
      </Card>

      <ProUpgradeModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        onUpgraded={load}
      />
    </>
  );
}
