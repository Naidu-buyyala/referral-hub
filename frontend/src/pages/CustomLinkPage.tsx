import { useState } from "react";
import { ArrowRight, Link2, Loader2, ShieldCheck } from "lucide-react";
import { Card, useToast } from "../components/ui";
import { useAuth } from "../context/AuthContext";

interface CustomLinkPageProps {
  onNavigate: (path: string) => void;
}

export default function CustomLinkPage({ onNavigate }: CustomLinkPageProps) {
  const { user, authFetch } = useAuth();
  const { pushToast } = useToast();
  const [jobUrl, setJobUrl] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!user) {
      onNavigate("/login");
      return;
    }
    setLoading(true);
    try {
      const res = await authFetch("/api/v1/referrals/custom-link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_url: jobUrl.trim(),
          company_name: companyName.trim() || null,
          job_title: jobTitle.trim() || null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || "Could not process link.");
      pushToast({
        type: "success",
        title: `Matched ${data.company_name}`,
        description: `Referral fee: ₹${data.referral_fee_inr}. Routing to checkout...`,
      });
      onNavigate(data.checkout_url);
    } catch (err) {
      pushToast({
        type: "error",
        title: "Invalid link",
        description: err instanceof Error ? err.message : "Failed",
      });
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl px-4 py-12">
      <Card className="p-6 sm:p-8">
        <div className="flex items-center gap-2 text-indigo-600">
          <Link2 className="h-5 w-5" />
          <span className="text-xs font-bold uppercase tracking-wider">Custom Intake</span>
        </div>
        <h1 className="mt-2 text-2xl font-bold text-slate-900">Paste Any Job Link</h1>
        <p className="mt-1 text-sm text-slate-600">
          Don&apos;t see a role in our search yet? Paste a Workday, Greenhouse, Lever, Ashby, or LinkedIn job URL and we&apos;ll route it straight to verified referrers.
        </p>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">External Job URL *</label>
            <input
              required
              type="url"
              value={jobUrl}
              onChange={(e) => setJobUrl(e.target.value)}
              placeholder="https://boards.greenhouse.io/company/jobs/123456"
              className="w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">Company Name (Optional)</label>
              <input
                type="text"
                value={companyName}
                onChange={(e) => setCompanyName(e.target.value)}
                placeholder="Auto-detected from URL"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">Job Title (Optional)</label>
              <input
                type="text"
                value={jobTitle}
                onChange={(e) => setJobTitle(e.target.value)}
                placeholder="e.g. Senior Backend Engineer"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
              />
            </div>
          </div>
          <p className="flex items-center gap-1.5 text-xs text-slate-500">
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
            Standard tier defaults to ₹99 (auto-matched to ₹149 / ₹199 for Tier-1/2 companies).
          </p>
          <button
            type="submit"
            disabled={loading}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRight className="h-4 w-4" />}
            Continue to Referral Checkout
          </button>
        </form>
      </Card>
    </div>
  );
}
