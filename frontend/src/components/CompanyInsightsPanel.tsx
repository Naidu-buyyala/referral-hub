import { useCallback, useEffect, useState } from "react";
import {
  Award,
  IndianRupee,
  Loader2,
  MapPin,
  MessageSquarePlus,
  Search,
  ShieldCheck,
  ThumbsUp,
} from "lucide-react";
import { Badge, Card, EmptyState, SkeletonCard, useToast } from "./ui";
import SubmitCompanyInsightModal from "./SubmitCompanyInsightModal";
import { useAuth } from "../context/AuthContext";
import { apiUrl } from "../services/apiBase";
import type {
  CompanyInsightOut,
  CompanyInsightsListResponse,
} from "../types/job";

interface CompanyInsightsPanelProps {
  companyId: string;
  companyName: string;
  defaultRoleTitle?: string;
  defaultLocation?: string;
  defaultExperienceYears?: number | null;
  onRequireLogin: () => void;
  onCountChange?: (newTotal: number) => void;
}

export default function CompanyInsightsPanel({
  companyId,
  companyName,
  defaultRoleTitle,
  defaultLocation,
  defaultExperienceYears,
  onRequireLogin,
  onCountChange,
}: CompanyInsightsPanelProps) {
  const { user, authFetch } = useAuth();
  const { pushToast } = useToast();

  const [data, setData] = useState<CompanyInsightsListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [roleFilter, setRoleFilter] = useState("");
  const [minExpFilter, setMinExpFilter] = useState<string>("");
  const [sortBy, setSortBy] = useState<"recent" | "helpful">("recent");
  const [togglingId, setTogglingId] = useState<number | null>(null);
  const [shareModalOpen, setShareModalOpen] = useState(false);

  const loadInsights = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (roleFilter.trim()) params.set("role", roleFilter.trim());
      if (minExpFilter !== "") params.set("min_exp", minExpFilter);
      params.set("sort", sortBy);

      const url = `/api/v1/companies/${companyId}/insights?${params.toString()}`;
      const res = user
        ? await authFetch(url)
        : await fetch(apiUrl(url));
      if (!res.ok) throw new Error("Could not load company insights");
      const json: CompanyInsightsListResponse = await res.json();
      setData(json);
      onCountChange?.(json.summary.total_entries);
    } catch {
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [companyId, roleFilter, minExpFilter, sortBy, user, authFetch, onCountChange]);

  useEffect(() => {
    loadInsights();
  }, [loadInsights]);

  async function handleHelpfulToggle(insightId: number) {
    if (!user) {
      onRequireLogin();
      return;
    }
    setTogglingId(insightId);
    try {
      const res = await authFetch(`/api/v1/insights/${insightId}/helpful`, {
        method: "POST",
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json?.detail || "Could not update vote");
      setData((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          items: prev.items.map((item) =>
            item.id === insightId
              ? {
                  ...item,
                  helpful_count: json.helpful_count,
                  upvoted_by_me: json.upvoted_by_me,
                }
              : item
          ),
        };
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Upvote failed",
        description: err instanceof Error ? err.message : "Could not update helpful vote",
      });
    } finally {
      setTogglingId(null);
    }
  }

  function handleOpenShare() {
    if (!user) {
      pushToast({
        type: "info",
        title: "Sign in to contribute",
        description: "Sign in so we can verify your badge—your name is never displayed publicly.",
      });
      onRequireLogin();
      return;
    }
    setShareModalOpen(true);
  }

  const summary = data?.summary;
  const items = data?.items ?? [];

  function outcomeVariant(outcome: string): "emerald" | "rose" | "amber" | "indigo" {
    if (outcome === "Offer Received") return "emerald";
    if (outcome === "Rejected") return "rose";
    if (outcome === "In Progress") return "amber";
    return "indigo";
  }

  function difficultyVariant(diff: string): "emerald" | "amber" | "rose" {
    if (diff === "Easy") return "emerald";
    if (diff === "Hard") return "rose";
    return "amber";
  }

  return (
    <div className="space-y-4">
      {/* Compensation & Interview Snapshot */}
      <Card
        padding="md"
        className="border-indigo-200/80 bg-gradient-to-br from-slate-50 via-white to-indigo-50/50"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-1.5 text-xs font-bold tracking-wider text-indigo-700 uppercase">
              <IndianRupee className="h-3.5 w-3.5" />
              Compensation &amp; Interview Snapshot
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              100% anonymized experiences and INR CTC benchmarks shared by{" "}
              {companyName} employees &amp; candidates.
            </p>
          </div>
          <button
            type="button"
            onClick={handleOpenShare}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" />
            Share Anonymous Experience / CTC
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200/80 bg-white p-3">
            <span className="text-[11px] font-bold text-slate-400 uppercase">
              Total CTC Range (LPA)
            </span>
            <div className="mt-1 font-mono text-sm font-extrabold text-slate-900 tabular-nums">
              {summary && summary.min_total_ctc_lpa !== null && summary.max_total_ctc_lpa !== null
                ? summary.min_total_ctc_lpa === summary.max_total_ctc_lpa
                  ? `₹${summary.max_total_ctc_lpa.toFixed(1)} LPA`
                  : `₹${summary.min_total_ctc_lpa.toFixed(1)} – ₹${summary.max_total_ctc_lpa.toFixed(1)} LPA`
                : "No CTC data yet"}
            </div>
            {summary?.median_total_ctc_lpa !== null &&
              summary?.median_total_ctc_lpa !== undefined && (
                <div className="mt-0.5 font-mono text-[11px] text-emerald-700 tabular-nums">
                  Median Total: ₹{summary.median_total_ctc_lpa.toFixed(1)} LPA
                </div>
              )}
          </div>

          <div className="rounded-xl border border-slate-200/80 bg-white p-3">
            <span className="text-[11px] font-bold text-slate-400 uppercase">
              Fixed Base Range
            </span>
            <div className="mt-1 font-mono text-sm font-extrabold text-slate-900 tabular-nums">
              {summary && summary.min_base_ctc_lpa !== null && summary.max_base_ctc_lpa !== null
                ? summary.min_base_ctc_lpa === summary.max_base_ctc_lpa
                  ? `₹${summary.max_base_ctc_lpa.toFixed(1)} LPA`
                  : `₹${summary.min_base_ctc_lpa.toFixed(1)} – ₹${summary.max_base_ctc_lpa.toFixed(1)} LPA`
                : "Pending submissions"}
            </div>
            <div className="mt-0.5 text-[11px] text-slate-500">
              {summary?.total_entries ?? 0} verified insights
            </div>
          </div>

          <div className="rounded-xl border border-slate-200/80 bg-white p-3">
            <span className="text-[11px] font-bold text-slate-400 uppercase">
              Typical Difficulty &amp; Rounds
            </span>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              {summary?.avg_difficulty ? (
                <Badge variant={difficultyVariant(summary.avg_difficulty)}>
                  {summary.avg_difficulty} Avg
                </Badge>
              ) : (
                <span className="text-xs text-slate-500">—</span>
              )}
            </div>
            {summary && summary.common_rounds.length > 0 && (
              <div className="mt-1.5 flex flex-wrap gap-1">
                {summary.common_rounds.map((tag) => (
                  <span
                    key={tag}
                    className="rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700"
                  >
                    {tag}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      </Card>

      {/* Filter & Sort Controls */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[180px] flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            placeholder="Filter by role (e.g. SDE, Data)..."
            className="w-full rounded-xl border border-slate-200 bg-white py-1.5 pr-3 pl-8 text-xs focus:border-indigo-500 focus:outline-none"
          />
        </div>
        <select
          value={minExpFilter}
          onChange={(e) => setMinExpFilter(e.target.value)}
          className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">Any Experience</option>
          <option value="0">0+ yrs</option>
          <option value="3">3+ yrs</option>
          <option value="5">5+ yrs</option>
          <option value="8">8+ yrs</option>
        </select>
        <select
          value={sortBy}
          onChange={(e) => setSortBy(e.target.value as "recent" | "helpful")}
          className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-indigo-500 focus:outline-none"
        >
          <option value="recent">Most Recent</option>
          <option value="helpful">Most Helpful</option>
        </select>
      </div>

      {/* Insight Cards */}
      {loading ? (
        <div className="space-y-3">
          <SkeletonCard rows={3} />
          <SkeletonCard rows={2} />
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          title={`No ${companyName} insights yet`}
          description={`Be the first to share anonymous interview rounds or INR CTC benchmarks for ${companyName}. Your identity is never disclosed.`}
          action={
            <button
              type="button"
              onClick={handleOpenShare}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
            >
              <MessageSquarePlus className="h-3.5 w-3.5" />
              Share Anonymous Experience / CTC
            </button>
          }
        />
      ) : (
        <div className="space-y-3">
          {items.map((item: CompanyInsightOut) => {
            const isVerifiedEmp = item.contributor_badge.includes("Employee");
            const isVerifiedCand = item.contributor_badge.includes("Candidate") &&
              item.contributor_badge.startsWith("Verified");

            return (
              <Card key={item.id} padding="md" className="space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge
                      variant={
                        isVerifiedEmp
                          ? "emerald"
                          : isVerifiedCand
                            ? "indigo"
                            : "neutral"
                      }
                    >
                      <ShieldCheck className="h-3 w-3" />
                      {item.contributor_badge}
                    </Badge>
                    <Badge variant={outcomeVariant(item.interview_outcome)}>
                      {item.interview_outcome === "Offer Received" && (
                        <Award className="h-3 w-3" />
                      )}
                      {item.interview_outcome}
                    </Badge>
                    <Badge variant={difficultyVariant(item.difficulty)}>
                      {item.difficulty}
                    </Badge>
                  </div>
                  <span className="text-[11px] font-medium text-slate-400">
                    {item.created_at}
                  </span>
                </div>

                <div>
                  <h4 className="font-heading text-sm font-bold text-slate-900">
                    {item.role_title}
                  </h4>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-600">
                    <span className="rounded-md bg-amber-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-800 tabular-nums">
                      {item.experience_years}+ yrs
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <MapPin className="h-3 w-3 text-slate-400" />
                      {item.location}
                    </span>
                    {(item.base_ctc_lpa !== null || item.total_ctc_lpa !== null) && (
                      <span className="rounded-md bg-emerald-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-800 tabular-nums">
                        {item.base_ctc_lpa !== null ? `Base: ₹${item.base_ctc_lpa} LPA` : ""}
                        {item.base_ctc_lpa !== null && item.total_ctc_lpa !== null ? " • " : ""}
                        {item.total_ctc_lpa !== null ? `Total: ₹${item.total_ctc_lpa} LPA` : ""}
                      </span>
                    )}
                  </div>
                </div>

                {item.rounds_summary.length > 0 && (
                  <div className="space-y-1.5 rounded-xl border border-slate-100 bg-slate-50/70 p-3">
                    <div className="text-[11px] font-bold tracking-wider text-slate-500 uppercase">
                      Interview Rounds
                    </div>
                    <div className="space-y-1.5">
                      {item.rounds_summary.map((rnd, idx) => (
                        <div key={idx} className="text-xs text-slate-700">
                          <span className="font-semibold text-slate-900">
                            {idx + 1}. {rnd.round}:
                          </span>{" "}
                          {rnd.topics}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {item.interview_tips && (
                  <p className="text-xs leading-relaxed text-slate-700">
                    <span className="font-semibold text-slate-900">Prep Tips: </span>
                    {item.interview_tips}
                  </p>
                )}

                <div className="flex items-center justify-end border-t border-slate-100 pt-2">
                  <button
                    type="button"
                    disabled={togglingId === item.id}
                    onClick={() => handleHelpfulToggle(item.id)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-semibold tabular-nums transition ${
                      item.upvoted_by_me
                        ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    {togglingId === item.id ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <ThumbsUp className="h-3 w-3" />
                    )}
                    Helpful ({item.helpful_count})
                  </button>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <SubmitCompanyInsightModal
        open={shareModalOpen}
        onClose={() => setShareModalOpen(false)}
        companyId={companyId}
        companyName={companyName}
        defaultRoleTitle={defaultRoleTitle}
        defaultLocation={defaultLocation}
        defaultExperienceYears={defaultExperienceYears}
        onSubmitted={() => {
          loadInsights();
        }}
      />
    </div>
  );
}
