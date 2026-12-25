import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  BadgeCheck,
  Calendar,
  CheckCircle2,
  Loader2,
  RefreshCw,
  Save,
  ShieldCheck,
  Wallet,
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
import type { ReferrerEarningsResponse, UpiDetailsOut } from "../types/job";

interface ReferrerEarningsPageProps {
  onNavigateToLogin: () => void;
  onNavigateToVerify: () => void;
}

export default function ReferrerEarningsPage({
  onNavigateToLogin,
  onNavigateToVerify,
}: ReferrerEarningsPageProps) {
  const { user, loading: authLoading, authFetch } = useAuth();
  const { pushToast } = useToast();

  const [data, setData] = useState<ReferrerEarningsResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const [upiId, setUpiId] = useState("");
  const [holderName, setHolderName] = useState("");
  const [savingUpi, setSavingUpi] = useState(false);

  const loadEarnings = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    try {
      const res = await authFetch("/api/v1/payouts/my-earnings");
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(json?.detail || "Failed to load earnings");
      }
      const typed = json as ReferrerEarningsResponse;
      setData(typed);
      setUpiId(typed.upi_details.upi_id ?? "");
      setHolderName(typed.upi_details.account_holder_name ?? "");
    } catch (err) {
      pushToast({
        type: "error",
        title: "Could Not Load Earnings",
        description: err instanceof Error ? err.message : "Failed to load earnings",
      });
    } finally {
      setLoading(false);
    }
  }, [user, authFetch, pushToast]);

  useEffect(() => {
    if (user) loadEarnings();
  }, [user, loadEarnings]);

  async function handleSaveUpi(e: FormEvent) {
    e.preventDefault();
    setSavingUpi(true);
    try {
      const res = await authFetch("/api/v1/payouts/upi", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          upi_id: upiId,
          account_holder_name: holderName,
        }),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(json?.detail || "Failed to save UPI details");
      }
      const saved = json as UpiDetailsOut;
      setData((prev) => (prev ? { ...prev, upi_details: saved } : prev));
      pushToast({
        type: "success",
        title: "UPI Destination Verified",
        description: `Saturday payouts will route to ${saved.upi_id}`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Invalid UPI Details",
        description: err instanceof Error ? err.message : "Failed to save UPI",
      });
    } finally {
      setSavingUpi(false);
    }
  }

  if (authLoading) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
        <SkeletonCard rows={3} />
      </div>
    );
  }

  if (!user) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState
          title="Sign in to view Referrer Earnings"
          description="Track upcoming Saturday payouts, UPI settings, and settled UTR receipts."
          icon={<Wallet className="h-8 w-8" />}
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

  if (user.referrer_verification?.verification_status !== "approved") {
    return (
      <div className="mx-auto max-w-xl px-4 py-16">
        <EmptyState
          title="Referrer Verification Required"
          description="Verify your corporate work email and complete approval to unlock referral payouts."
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

  const completedCount = data?.ledger.length ?? 0;

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <Card padding="lg" className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <CompanyLogo
            companyName={user.referrer_verification.company_name}
            size="lg"
          />
          <div>
            <h1 className="font-heading text-xl font-extrabold text-slate-950 sm:text-2xl">
              Earnings &amp; Weekly Saturday Payouts
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              Verified referrals settle every Saturday via UPI based on the company&apos;s payout tier.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={loadEarnings}
          disabled={loading}
          className="inline-flex items-center gap-2 self-start rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:self-center"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </Card>

      {/* Fintech KPI Summary Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Card padding="lg" className="border-indigo-200/80">
          <div className="flex items-center justify-between text-xs font-bold tracking-wider text-indigo-700 uppercase">
            <span>Next Saturday Payout</span>
            <Calendar className="h-4 w-4" />
          </div>
          <div className="mt-3 font-mono text-3xl font-extrabold text-slate-950 tabular-nums">
            ₹{(data?.scheduled_saturday_payout_inr ?? 0).toLocaleString()}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Batch Date:{" "}
            <span className="font-mono font-semibold text-slate-700">
              {data?.upcoming_saturday ?? "—"}
            </span>
          </p>
        </Card>

        <Card padding="lg" className="border-emerald-200/80">
          <div className="flex items-center justify-between text-xs font-bold tracking-wider text-emerald-700 uppercase">
            <span>Total Earned &amp; Settled</span>
            <Wallet className="h-4 w-4" />
          </div>
          <div className="mt-3 font-mono text-3xl font-extrabold text-slate-950 tabular-nums">
            ₹{(data?.total_paid_out_inr ?? 0).toLocaleString()}
          </div>
          <p className="mt-1 text-xs text-slate-500">Paid via UPI transfer</p>
        </Card>

        <Card padding="lg">
          <div className="flex items-center justify-between text-xs font-bold tracking-wider text-slate-500 uppercase">
            <span>Completed Referrals</span>
            <CheckCircle2 className="h-4 w-4 text-indigo-600" />
          </div>
          <div className="mt-3 font-mono text-3xl font-extrabold text-slate-950 tabular-nums">
            {completedCount}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Gross Volume:{" "}
            <span className="font-mono font-semibold tabular-nums">
              ₹{(data?.total_gross_inr ?? 0).toLocaleString()}
            </span>
          </p>
        </Card>
      </div>

      {/* UPI Destination Card */}
      <Card padding="lg">
        <form onSubmit={handleSaveUpi} className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-heading text-base font-bold text-slate-900">
                UPI Payout Destination
              </h2>
              <p className="text-xs text-slate-500">
                Saturday settlements route directly to this verified UPI address.
              </p>
            </div>
            {data?.upi_details.upi_id && (
              <Badge variant="emerald">
                <BadgeCheck className="h-3.5 w-3.5" />
                UPI Saved
              </Badge>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                UPI ID
              </label>
              <input
                type="text"
                required
                value={upiId}
                onChange={(e) => setUpiId(e.target.value)}
                placeholder="e.g. priya.nair@okicici"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 font-mono text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                Account Holder Name
              </label>
              <input
                type="text"
                required
                value={holderName}
                onChange={(e) => setHolderName(e.target.value)}
                placeholder="e.g. Priya Nair"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div className="flex items-end">
              <button
                type="submit"
                disabled={savingUpi}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-60 sm:w-auto"
              >
                {savingUpi ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Save className="h-4 w-4" />
                )}
                Save UPI Details
              </button>
            </div>
          </div>
        </form>
      </Card>

      {/* Ledger Table */}
      <Card padding="none" className="overflow-hidden">
        <div className="border-b border-slate-200 px-6 py-4">
          <h2 className="font-heading text-base font-bold text-slate-900">
            Transaction Ledger
          </h2>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-bold tracking-wider text-slate-500 uppercase">
              <tr>
                <th className="px-6 py-3">Candidate</th>
                <th className="px-4 py-3">Role &amp; Company</th>
                <th className="px-4 py-3">Gross</th>
                <th className="px-4 py-3">Fee</th>
                <th className="px-4 py-3">Net Payout</th>
                <th className="px-4 py-3">Saturday Batch</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-6 py-3">UTR Receipt</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-6 py-12 text-center text-slate-500">
                    Loading ledger...
                  </td>
                </tr>
              ) : !data || data.ledger.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-6 py-14 text-center text-slate-500">
                    No approved referrals in your ledger yet.
                  </td>
                </tr>
              ) : (
                data.ledger.map((row) => (
                  <tr key={row.id} className="transition hover:bg-slate-50/80">
                    <td className="px-6 py-3.5 font-semibold text-slate-900">
                      {row.candidate_name}
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-2.5">
                        <CompanyLogo companyName={row.company_name} size="sm" />
                        <div>
                          <div className="font-medium text-slate-800">{row.job_title}</div>
                          <div className="text-xs text-slate-500">{row.company_name}</div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-600 tabular-nums">
                      ₹{row.gross_amount_inr}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-400 tabular-nums">
                      -₹{row.platform_fee_inr}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-sm font-bold text-emerald-700 tabular-nums">
                      ₹{row.net_payout_inr}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-700 tabular-nums">
                      {row.payout_batch_saturday}
                    </td>
                    <td className="px-4 py-3.5">
                      <Badge
                        variant={row.payout_status === "paid_out" ? "emerald" : "amber"}
                      >
                        {row.payout_status === "paid_out"
                          ? "Paid Out"
                          : "Scheduled (Sat)"}
                      </Badge>
                    </td>
                    <td className="px-6 py-3.5 font-mono text-xs text-slate-600">
                      {row.payout_reference_utr ?? "—"}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
