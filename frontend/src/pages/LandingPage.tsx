import { useEffect, useState } from "react";
import {
  ArrowRight,
  BadgeCheck,
  Briefcase,
  Calendar,
  CheckCircle2,
  Clock,
  Lock,
  MapPin,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Wallet,
} from "lucide-react";
import {
  AndroidLogo,
  AppleLogo,
  Badge,
  Card,
  CompanyLogo,
  MobileAppDownloadModal,
  SkeletonCard,
  useMobileAppDownload,
} from "../components/ui";
import { apiUrl } from "../services/apiBase";
import type { JobCardOut, SupportedCompanyOut } from "../types/job";

interface LandingPageProps {
  onExploreJobs: (companyFilter?: string) => void;
  onOpenJob?: (job: JobCardOut) => void;
  onRequestReferral?: (job: JobCardOut) => void;
  onBecomeReferrer: () => void;
  onOpenCustomJob?: () => void;
}

function formatPostedDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  const diffDays = Math.floor((Date.now() - dt.getTime()) / (1000 * 60 * 60 * 24));
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "1d ago";
  if (diffDays < 30) return `${diffDays}d ago`;
  return dt.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export default function LandingPage({
  onExploreJobs,
  onOpenJob,
  onRequestReferral,
  onBecomeReferrer,
  onOpenCustomJob,
}: LandingPageProps) {
  const [companiesList, setCompaniesList] = useState<SupportedCompanyOut[]>([]);
  const [featuredJobs, setFeaturedJobs] = useState<JobCardOut[]>([]);
  const [publicStats, setPublicStats] = useState<{
    total_companies: number;
    total_active_roles: number;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const appDl = useMobileAppDownload();

  useEffect(() => {
    let active = true;
    async function loadLandingData() {
      setLoading(true);
      try {
        const [cRes, jRes, sRes] = await Promise.all([
          fetch(apiUrl("/api/v1/companies?limit=15&has_active_jobs=false")),
          fetch(apiUrl("/api/v1/jobs?page=1&page_size=4&sort_by=newest")),
          fetch(apiUrl("/api/v1/public/stats")),
        ]);
        if (cRes.ok && active) {
          const data: SupportedCompanyOut[] = await cRes.json();
          setCompaniesList(Array.isArray(data) ? data : []);
        }
        if (jRes.ok && active) {
          const data = await jRes.json();
          setFeaturedJobs(data.items ?? []);
        }
        if (sRes.ok && active) {
          setPublicStats(await sRes.json());
        }
      } catch {
        // graceful fallback if backend offline
      } finally {
        if (active) setLoading(false);
      }
    }
    loadLandingData();
    return () => {
      active = false;
    };
  }, []);

  const companies = [...companiesList].sort((a, b) => {
    const aHas = (a.verified_referrers_count ?? 0) > 0 ? 1 : 0;
    const bHas = (b.verified_referrers_count ?? 0) > 0 ? 1 : 0;
    if (aHas !== bHas) return bHas - aHas;
    return a.name.localeCompare(b.name);
  });

  return (
    <div className="pb-20">
      {/* Hero Section */}
      <section className="relative overflow-hidden border-b border-slate-200/80 bg-white">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 -top-24 h-72 bg-gradient-to-b from-indigo-50/90 via-slate-50/40 to-transparent"
        />
        <div className="relative mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
          <div className="mx-auto max-w-3xl text-center">
            <Badge variant="indigo" className="px-3 py-1 text-xs font-semibold">
              <ShieldCheck className="h-3.5 w-3.5" />
              24-Hour SLA Escrow Protection • Verified India Tech Roles
            </Badge>

            <h1 className="mt-5 font-heading text-3xl font-extrabold tracking-tight text-slate-950 sm:text-5xl sm:leading-[1.12]">
              Get Referred Directly Inside India&apos;s Top Tech Companies —{" "}
              <span className="text-indigo-600">Guaranteed in 24 Hours</span>
            </h1>

            <p className="mx-auto mt-5 max-w-2xl text-base leading-relaxed text-slate-600 sm:text-lg">
              Skip the ATS black hole. Connect directly with work-email-verified
              employees across{" "}
              {publicStats && publicStats.total_companies >= 10000
                ? `${publicStats.total_companies.toLocaleString()}+`
                : "10,000+"}{" "}
              companies &amp; high-growth startups in India—including Google, Amazon,
              Microsoft, Atlassian, NVIDIA &amp; Razorpay—backed by 100% automatic
              escrow refund if your referral isn&apos;t submitted in 24 hours.
            </p>

            <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <button
                type="button"
                onClick={() => onExploreJobs()}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-6 py-3.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700 sm:w-auto"
              >
                Explore Verified Jobs
                <ArrowRight className="h-4 w-4" />
              </button>

              <button
                type="button"
                onClick={onBecomeReferrer}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-6 py-3.5 text-sm font-semibold text-slate-800 shadow-2xs transition hover:border-indigo-300 hover:bg-slate-50 sm:w-auto"
              >
                <Wallet className="h-4 w-4 text-emerald-600" />
                Become a Verified Referrer
              </button>
            </div>

            {onOpenCustomJob && (
              <div className="mt-4 flex items-center justify-center">
                <button
                  type="button"
                  onClick={onOpenCustomJob}
                  className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-600 transition hover:text-indigo-800 hover:underline"
                >
                  Have a career portal URL or Job ID not listed yet? Submit Custom Job Link
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>

          {/* Live Company Logo Strip */}
          {companies.length > 0 && (
            <div className="mx-auto mt-14 max-w-6xl">
              <p className="mb-4 text-center text-xs font-semibold tracking-wider text-slate-400 uppercase">
                Top Product Companies Hiring via Referrals
              </p>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                {companies.map((c) => {
                  const hasVerified = (c.verified_referrers_count ?? 0) > 0;
                  return (
                    <button
                      key={c.slug}
                      type="button"
                      onClick={() => onExploreJobs(c.name)}
                      className="group flex items-center justify-between gap-2 rounded-2xl border border-slate-200/80 bg-white p-3.5 text-left shadow-xs transition-all hover:-translate-y-0.5 hover:border-indigo-300 hover:shadow-md"
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        <CompanyLogo
                          companyName={c.name}
                          logoUrl={c.logo_url}
                          brandColor={c.brand_color}
                          size="md"
                        />
                        <div className="min-w-0">
                          <div className="truncate text-xs font-bold text-slate-900 group-hover:text-indigo-700 sm:text-sm">
                            {c.name}
                          </div>
                          <div
                            className={`truncate text-[11px] font-medium ${
                              hasVerified ? "text-emerald-700" : "text-slate-400"
                            }`}
                          >
                            {hasVerified
                              ? "Verified Referrers Active"
                              : "Direct Referral Ready"}
                          </div>
                        </div>
                      </div>
                      {hasVerified && (
                        <span
                          title={`${c.verified_referrers_count} verified referrer(s) active`}
                          className="h-2 w-2 shrink-0 rounded-full bg-emerald-500 ring-4 ring-emerald-50"
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Web-Only Mobile App Download Strip */}
      {!appDl.isNative && (
        <section className="border-b border-slate-200/80 bg-gradient-to-r from-indigo-50/70 via-white to-emerald-50/60">
          <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-4 px-4 py-5 sm:flex-row sm:items-center sm:px-6 lg:px-8">
            <div className="flex items-center gap-3.5">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-indigo-600 text-white shadow-xs">
                <Smartphone className="h-5 w-5" />
              </div>
              <div>
                <h2 className="font-heading text-sm font-bold text-slate-900 sm:text-base">
                  Get the ReferHub Mobile App
                </h2>
                <p className="text-xs text-slate-600">
                  Track 24-hour SLA timers, respond to candidate referrals instantly, and stay synced across Web, Android, and iOS.
                </p>
              </div>
            </div>
            <div className="flex w-full flex-wrap items-center gap-2.5 sm:w-auto">
              <button
                type="button"
                onClick={appDl.handleAndroidClick}
                className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 shadow-2xs transition hover:border-emerald-300 hover:bg-emerald-50/50 sm:flex-initial"
              >
                <AndroidLogo className="h-4 w-4 text-emerald-600" />
                Download for Android (.APK)
              </button>
              <button
                type="button"
                onClick={appDl.handleIosClick}
                className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white shadow-2xs transition hover:bg-slate-800 sm:flex-initial"
              >
                <AppleLogo className="h-4 w-4 text-white" />
                Install on iOS (Apple)
              </button>
            </div>
          </div>
        </section>
      )}

      {/* 3-Step Visual Explainer */}
      <section
        id="how-it-works"
        className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8"
      >
        <div className="mx-auto max-w-2xl text-center">
          <span className="text-xs font-bold tracking-wider text-indigo-600 uppercase">
            Trust-First Architecture
          </span>
          <h2 className="mt-2 font-heading text-2xl font-extrabold tracking-tight text-slate-950 sm:text-3xl">
            How ReferHub Works
          </h2>
          <p className="mt-2 text-sm text-slate-600">
            Zero guesswork, zero ghosting. Every step is verified and protected.
          </p>
        </div>

        <div className="mt-10 grid grid-cols-1 gap-6 md:grid-cols-3">
          <Card padding="lg" className="relative">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <Sparkles className="h-5 w-5" />
            </div>
            <div className="mt-4 font-mono text-xs font-bold text-indigo-600">
              STEP 01
            </div>
            <h3 className="mt-1 text-lg font-bold text-slate-900">
              Match &amp; Request (≥80% Profile)
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">
              Complete your profile + PDF resume to unlock the 80% readiness gate. Check
              your instant role match score before sending a tailored pitch.
            </p>
          </Card>

          <Card padding="lg" className="relative">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
              <Lock className="h-5 w-5" />
            </div>
            <div className="mt-4 font-mono text-xs font-bold text-amber-600">
              STEP 02
            </div>
            <h3 className="mt-1 text-lg font-bold text-slate-900">
              Held Safely in Escrow (24h SLA)
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">
              Your referral fee is held safely in escrow and broadcast to
              work-email-verified employees inside your target company with a
              live 24-hour SLA countdown.
            </p>
          </Card>

          <Card padding="lg" className="relative">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
              <CheckCircle2 className="h-5 w-5" />
            </div>
            <div className="mt-4 font-mono text-xs font-bold text-emerald-600">
              STEP 03
            </div>
            <h3 className="mt-1 text-lg font-bold text-slate-900">
              Verified Proof or Instant Refund
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">
              The referrer uploads portal confirmation proof for admin review before
              Saturday payout. If unfulfilled within 24h, escrow auto-refunds 100%.
            </p>
          </Card>
        </div>
      </section>

      {/* Live Featured Jobs Preview */}
      <section className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <span className="text-xs font-bold tracking-wider text-indigo-600 uppercase">
              Recently Posted Jobs
            </span>
            <h2 className="mt-1 font-heading text-2xl font-extrabold tracking-tight text-slate-950">
              Featured India Openings
            </h2>
          </div>
          <button
            type="button"
            onClick={() => onExploreJobs()}
            className="inline-flex items-center gap-1.5 text-sm font-semibold text-indigo-600 hover:text-indigo-800"
          >
            View all verified jobs
            <ArrowRight className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-6">
          {loading ? (
            <SkeletonCard rows={2} />
          ) : featuredJobs.length === 0 ? (
            <Card className="text-center text-sm text-slate-500">
              Open{" "}
              <button
                type="button"
                onClick={() => onExploreJobs()}
                className="font-semibold text-indigo-600 underline"
              >
                Verified Jobs
              </button>{" "}
              to explore live synced openings.
            </Card>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {featuredJobs.map((job) => {
                const openThisJob = () => {
                  if (onOpenJob) {
                    onOpenJob(job);
                  } else {
                    onExploreJobs(job.company_name);
                  }
                };
                return (
                <Card
                  key={job.id}
                  interactive
                  padding="md"
                  className="cursor-pointer"
                  onClick={openThisJob}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <CompanyLogo companyName={job.company_name} size="lg" />
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-bold text-slate-800">
                            {job.company_name}
                          </span>
                          {job.verified_referrers_count > 0 && (
                            <Badge variant="emerald" className="py-0 text-[10px]">
                              <BadgeCheck className="h-3 w-3" />
                              {job.verified_referrers_count} Verified
                            </Badge>
                          )}
                        </div>
                        <div className="flex items-center gap-1 text-[11px] text-slate-500">
                          <Briefcase className="h-3 w-3" />
                          {job.normalized_role}
                        </div>
                      </div>
                    </div>
                    <div className="flex flex-col items-end gap-1.5">
                      {job.workplace_type &&
                        job.workplace_type.toLowerCase() !== "not specified" && (
                          <Badge variant="neutral">{job.workplace_type}</Badge>
                        )}
                      {formatPostedDate(job.posted_at) && (
                        <span className="inline-flex items-center gap-1 font-mono text-[11px] font-medium text-slate-400 tabular-nums">
                          <Calendar className="h-3 w-3" />
                          Posted {formatPostedDate(job.posted_at)}
                        </span>
                      )}
                    </div>
                  </div>

                  <h3 className="mt-3 line-clamp-1 text-base font-bold text-slate-900">
                    {job.title}
                  </h3>

                  <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-slate-500">
                    <span className="inline-flex items-center gap-1">
                      <MapPin className="h-3.5 w-3.5 text-slate-400" />
                      {job.locations.slice(0, 2).join(", ")}
                    </span>
                    {job.experience_label && (
                      <span className="inline-flex items-center gap-1 font-mono text-[11px] font-semibold text-amber-700 tabular-nums">
                        <Clock className="h-3 w-3" />
                        {job.experience_label}
                      </span>
                    )}
                  </div>

                  <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3">
                    <div className="flex flex-wrap gap-1">
                      {job.skills.slice(0, 3).map((s) => (
                        <span
                          key={s}
                          className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600"
                        >
                          {s}
                        </span>
                      ))}
                    </div>
                    <div className="flex items-center gap-3">
                      {job.verified_referrers_count > 0 && onRequestReferral && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onRequestReferral(job);
                          }}
                          className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-semibold text-white transition hover:bg-indigo-700"
                        >
                          Request Referral
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          openThisJob();
                        }}
                        className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:text-indigo-800"
                      >
                        Explore <ArrowRight className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                </Card>
                );
              })}
            </div>
          )}
        </div>
      </section>

      <MobileAppDownloadModal
        open={appDl.modalOpen}
        onClose={() => appDl.setModalOpen(false)}
        initialTab={appDl.initialTab}
        apkStatus={appDl.apkStatus}
      />
    </div>
  );
}
