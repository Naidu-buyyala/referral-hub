import { useEffect, useState } from "react";
import {
  ArrowLeft,
  BadgeCheck,
  Clock,
  ExternalLink,
  Loader2,
  MapPin,
  Share2,
  ShieldCheck,
  Users,
} from "lucide-react";
import { apiUrl } from "../services/apiBase";
import { Badge, Card, CompanyLogo } from "../components/ui";

interface PublicCompanyJob {
  id: string;
  external_job_id: string;
  title: string;
  normalized_role: string;
  locations: string[];
  workplace_type: string;
  experience_label: string | null;
  skills: string[];
  apply_url: string;
  posted_at: string | null;
  open_days: number;
  is_fresh: boolean;
}

interface PublicCompanyData {
  id: string;
  name: string;
  slug: string;
  logo_url: string | null;
  career_portal_url: string;
  ats_type: string | null;
  tier: string;
  referral_fee_inr: number;
  referrer_payout_inr: number;
  active_jobs_count: number;
  verified_referrers_count: number;
  median_claim_minutes: number | null;
  claim_samples_count: number;
  jobs: PublicCompanyJob[];
}

interface CompanyPublicPageProps {
  slug: string;
  onNavigate: (path: string) => void;
}

export default function CompanyPublicPage({ slug, onNavigate }: CompanyPublicPageProps) {
  const [data, setData] = useState<PublicCompanyData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    fetch(apiUrl(`/api/v1/public/companies/${encodeURIComponent(slug)}`))
      .then(async (res) => {
        const json = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(json?.detail || "Company not found.");
        return json as PublicCompanyData;
      })
      .then((json) => {
        if (!active) return;
        setData(json);
        document.title = `${json.name} Jobs & Verified Employee Referrals — ReferHub`;
        const meta = document.querySelector('meta[name="description"]');
        if (meta) {
          meta.setAttribute(
            "content",
            `Browse ${json.active_jobs_count} direct ATS-verified India openings at ${json.name}. Request verified employee referrals starting at ₹${json.referral_fee_inr} with 24h escrow guarantee.`
          );
        }
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load company.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [slug]);

  function shareOnWhatsApp() {
    if (!data) return;
    const text = `${data.name} has ${data.active_jobs_count} direct ATS-verified India job openings on ReferHub (referrals ₹${data.referral_fee_inr}, 24h escrow guarantee): ${window.location.href}`;
    window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, "_blank", "noopener,noreferrer");
  }

  if (loading) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center text-sm text-slate-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" />
        Loading verified openings...
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-16 text-center">
        <h1 className="text-xl font-bold text-slate-900">Company not found</h1>
        <p className="mt-2 text-sm text-slate-600">{error}</p>
        <button
          type="button"
          onClick={() => onNavigate("/verified-jobs")}
          className="mt-5 inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white"
        >
          <ArrowLeft className="h-4 w-4" />
          Browse Verified Jobs
        </button>
      </div>
    );
  }

  const claimLabel =
    data.median_claim_minutes !== null
      ? data.median_claim_minutes < 60
        ? `~${data.median_claim_minutes}m median`
        : `~${Math.round(data.median_claim_minutes / 60)}h median`
      : "New";

  return (
    <div className="mx-auto max-w-5xl px-4 py-8">
      <button
        type="button"
        onClick={() => onNavigate("/verified-jobs")}
        className="mb-4 inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-indigo-600"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        All Verified Jobs
      </button>

      <Card className="p-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div className="flex items-center gap-4">
            <CompanyLogo companyName={data.name} logoUrl={data.logo_url} size="lg" />
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-2xl font-bold text-slate-900">{data.name}</h1>
                <Badge variant="indigo">₹{data.referral_fee_inr} Referral</Badge>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                Direct ATS-synced India jobs · 24h Razorpay escrow refund SLA
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={shareOnWhatsApp}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-emerald-700"
          >
            <Share2 className="h-3.5 w-3.5" />
            Share on WhatsApp
          </button>
        </div>

        <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-[11px] font-medium text-slate-500">Active India Jobs</p>
            <p className="mt-0.5 text-lg font-bold text-slate-900">{data.active_jobs_count}</p>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="flex items-center gap-1 text-[11px] font-medium text-slate-500">
              <Users className="h-3 w-3" /> Verified Referrers
            </p>
            <p className="mt-0.5 text-lg font-bold text-slate-900">{data.verified_referrers_count}</p>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="flex items-center gap-1 text-[11px] font-medium text-slate-500">
              <Clock className="h-3 w-3" /> Claim Speed
            </p>
            <p className="mt-0.5 text-lg font-bold text-slate-900">{claimLabel}</p>
          </div>
          <div className="rounded-xl bg-emerald-50 p-3">
            <p className="flex items-center gap-1 text-[11px] font-medium text-emerald-700">
              <ShieldCheck className="h-3 w-3" /> Guarantee
            </p>
            <p className="mt-0.5 text-sm font-bold text-emerald-800">24h Auto-Refund</p>
          </div>
        </div>
      </Card>

      <div className="mt-6 space-y-3">
        {data.jobs.length === 0 ? (
          <Card className="p-8 text-center text-sm text-slate-500">
            No active India roles synced right now. Check back soon or{" "}
            <button
              type="button"
              onClick={() => onNavigate("/referrals/custom")}
              className="font-semibold text-indigo-600 underline"
            >
              paste any job link
            </button>
            .
          </Card>
        ) : (
          data.jobs.map((job) => (
            <Card key={job.id} className="p-5 transition hover:border-indigo-200">
              <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base font-bold text-slate-900">{job.title}</h2>
                    <Badge variant={job.is_fresh ? "emerald" : "amber"}>
                      <BadgeCheck className="mr-1 inline h-3 w-3" />
                      Direct ATS Verified · Open {job.open_days} {job.open_days === 1 ? "day" : "days"}
                    </Badge>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-slate-500">
                    <span className="inline-flex items-center gap-1">
                      <MapPin className="h-3 w-3" />
                      {job.locations.slice(0, 3).join(", ") || "India"}
                    </span>
                    {job.experience_label && <span>{job.experience_label}</span>}
                    <span className="capitalize">{job.workplace_type}</span>
                  </div>
                </div>

                <div className="flex shrink-0 flex-wrap gap-2">
                  <a
                    href={job.apply_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Portal
                    <ExternalLink className="h-3 w-3" />
                  </a>
                  <button
                    type="button"
                    onClick={() =>
                      onNavigate(
                        `/referrals/checkout?orgName=${encodeURIComponent(data.name)}&externalJobId=${encodeURIComponent(job.external_job_id)}`
                      )
                    }
                    className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    Request Referral · ₹{data.referral_fee_inr}
                  </button>
                </div>
              </div>
            </Card>
          ))
        )}
      </div>
    </div>
  );
}
