import { useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  ChevronRight,
  ClipboardList,
  ExternalLink,
  HelpCircle,
  ShieldCheck,
  Sparkles,
  ThumbsUp,
} from "lucide-react";
import { Badge, Card, EmptyState, Modal, SkeletonCard, useToast } from "./ui";
import { useAuth } from "../context/AuthContext";
import { apiUrl } from "../services/apiBase";
import { getJobSpecificCheatSheets } from "../data/interviewCheatSheets";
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
  experienceLabel?: string | null;
  jobSkills?: string[];
  jobDescription?: string;
  onRequireLogin: () => void;
  onCountChange?: (newTotal: number) => void;
}

export default function CompanyInsightsPanel({
  companyId,
  companyName,
  defaultRoleTitle,
  defaultExperienceYears,
  experienceLabel,
  jobSkills,
  jobDescription,
  onRequireLogin,
  onCountChange,
}: CompanyInsightsPanelProps) {
  const { user, authFetch } = useAuth();
  const { pushToast } = useToast();

  const [data, setData] = useState<CompanyInsightsListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [togglingId, setTogglingId] = useState<number | null>(null);
  const [cheatSheetOpen, setCheatSheetOpen] = useState(false);
  const [selectedRoundIdx, setSelectedRoundIdx] = useState(0);

  const onCountChangeRef = useRef(onCountChange);
  onCountChangeRef.current = onCountChange;

  const userId = user?.id ?? null;

  const loadInsights = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (defaultRoleTitle?.trim()) params.set("role_title", defaultRoleTitle.trim());
      if (defaultExperienceYears !== null && defaultExperienceYears !== undefined) {
        params.set("exp_years", String(defaultExperienceYears));
      }
      params.set("sort", "recent");

      const url = `/api/v1/companies/${companyId}/insights?${params.toString()}`;
      const res = userId ? await authFetch(url) : await fetch(apiUrl(url));
      if (!res.ok) throw new Error("Could not load interview guide");
      const json: CompanyInsightsListResponse = await res.json();
      setData(json);
      onCountChangeRef.current?.(json.summary.total_entries);
    } catch {
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [companyId, defaultRoleTitle, defaultExperienceYears, userId, authFetch]);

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
        title: "Vote failed",
        description: err instanceof Error ? err.message : "Could not update vote",
      });
    } finally {
      setTogglingId(null);
    }
  }

  function difficultyVariant(diff: string): "emerald" | "amber" | "rose" {
    if (diff === "Easy") return "emerald";
    if (diff === "Hard") return "rose";
    return "amber";
  }

  function openCheatSheetForRound(idx: number) {
    setSelectedRoundIdx(idx);
    setCheatSheetOpen(true);
  }

  const items = data?.items ?? [];
  const benchmark = data?.benchmark ?? null;
  const cheatData = getJobSpecificCheatSheets({
    companyName,
    jobTitle: defaultRoleTitle || benchmark?.role_title,
    roleCategory: benchmark?.role_category,
    skills: jobSkills,
    description: jobDescription,
    experienceLabel,
  });
  const roundSheets = cheatData.rounds;
  const activeSheet = roundSheets[selectedRoundIdx] ?? roundSheets[0];

  return (
    <div className="space-y-4">
      {loading ? (
        <div className="space-y-3">
          <SkeletonCard rows={3} />
          <SkeletonCard rows={2} />
        </div>
      ) : items.length === 0 && benchmark ? (
        <Card padding="md" className="space-y-4 border-indigo-200/80 bg-indigo-50/30">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant="amber">Tailored to This Role</Badge>
                <Badge variant="neutral">{benchmark.role_category}</Badge>
                <Badge variant="slate">{experienceLabel || benchmark.experience_band}</Badge>
              </div>
              <h4 className="mt-2 font-heading text-sm font-bold text-slate-900">
                {companyName} — {benchmark.role_title} Interview Guide
              </h4>
              {(cheatData.matchedSkills.length > 0 || cheatData.companyLensNote) && (
                <p className="mt-1 flex flex-wrap items-center gap-1 text-[11px] text-indigo-700">
                  <Sparkles className="h-3 w-3 shrink-0" />
                  <span>
                    Customized for{" "}
                    {cheatData.matchedSkills.length > 0
                      ? cheatData.matchedSkills.join(", ")
                      : companyName}
                    {cheatData.companyLensNote ? ` • ${cheatData.companyLensNote}` : ""}
                  </span>
                </p>
              )}
            </div>
            <Badge variant={difficultyVariant(benchmark.typical_difficulty)}>
              {benchmark.typical_difficulty} (Typical)
            </Badge>
          </div>

          <div>
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold tracking-wider text-slate-500 uppercase">
                Typical Interview Rounds
              </span>
              <span className="text-[10px] font-medium text-indigo-600">
                Click any round for expected questions
              </span>
            </div>
            <div className="mt-2 space-y-1.5">
              {benchmark.typical_rounds.map((r, idx) => (
                <button
                  key={`${r.round}-${idx}`}
                  type="button"
                  onClick={() =>
                    openCheatSheetForRound(Math.min(idx, roundSheets.length - 1))
                  }
                  className="flex w-full items-center justify-between gap-2 rounded-lg border border-slate-200/80 bg-white px-3 py-2 text-left text-xs transition hover:border-indigo-300 hover:bg-indigo-50/40"
                >
                  <span>
                    <span className="font-bold text-slate-900">
                      {idx + 1}. {r.round}:
                    </span>{" "}
                    <span className="text-slate-600">{r.topics}</span>
                  </span>
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
                </button>
              ))}
            </div>
          </div>

          {benchmark.prep_tips.length > 0 && (
            <div>
              <div className="text-[11px] font-bold tracking-wider text-slate-500 uppercase">
                Preparation Focus
              </div>
              <ul className="mt-1.5 list-disc space-y-1 pl-5 text-xs text-slate-700">
                {benchmark.prep_tips.map((tip, i) => (
                  <li key={i}>{tip}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Direct links to real candidate experiences on Glassdoor, AmbitionBox, GfG & LeetCode */}
          <div className="rounded-xl border border-slate-200/80 bg-white p-3">
            <div className="text-[11px] font-bold tracking-wider text-slate-500 uppercase">
              Real Candidate Experiences for {companyName}
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {cheatData.externalLinks.map((lnk) => (
                <a
                  key={lnk.site}
                  href={lnk.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
                >
                  <span>{lnk.label}</span>
                  <span className="rounded bg-white px-1 py-0.5 text-[9px] font-bold text-slate-500">
                    {lnk.badge}
                  </span>
                  <ExternalLink className="h-3 w-3 shrink-0 opacity-70" />
                </a>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-end border-t border-slate-200/70 pt-3">
            <button
              type="button"
              onClick={() => openCheatSheetForRound(0)}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
            >
              <ClipboardList className="h-3.5 w-3.5" />
              Interview Cheat Sheet
            </button>
          </div>
        </Card>
      ) : items.length === 0 ? (
        <EmptyState
          title={`No ${companyName} interview guide yet`}
          description="Check back soon or review the role description before applying."
        />
      ) : (
        <div className="space-y-3">
          {items.map((item: CompanyInsightOut) => {
            const isVerifiedEmp = item.contributor_badge.includes("Employee");
            return (
              <Card key={item.id} padding="md" className="space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge variant={isVerifiedEmp ? "emerald" : "slate"}>
                      <ShieldCheck className="h-3 w-3" />
                      {item.contributor_badge}
                    </Badge>
                    <Badge variant="neutral">{item.role_title}</Badge>
                    <Badge variant="slate">{item.experience_label}</Badge>
                    <Badge variant={difficultyVariant(item.difficulty)}>
                      {item.difficulty}
                    </Badge>
                  </div>
                  <span className="text-[11px] text-slate-400">{item.created_at}</span>
                </div>

                {item.rounds_summary.length > 0 && (
                  <div className="space-y-1.5">
                    {item.rounds_summary.map((rnd, idx) => (
                      <div
                        key={idx}
                        className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-700"
                      >
                        <span className="font-bold text-slate-900">
                          {idx + 1}. {rnd.round}:
                        </span>{" "}
                        {rnd.topics}
                      </div>
                    ))}
                  </div>
                )}

                {item.interview_tips && (
                  <p className="text-xs leading-relaxed text-slate-700">
                    {item.interview_tips}
                  </p>
                )}

                <div className="flex items-center justify-end border-t border-slate-100 pt-2">
                  <button
                    type="button"
                    disabled={togglingId === item.id}
                    onClick={() => handleHelpfulToggle(item.id)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                      item.upvoted_by_me
                        ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                        : "border-slate-200 bg-white text-slate-600 hover:border-indigo-200 hover:text-indigo-700"
                    }`}
                  >
                    <ThumbsUp className="h-3 w-3" />
                    Helpful ({item.helpful_count})
                  </button>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Interactive Round-by-Round Interview Cheat Sheet Modal */}
      <Modal
        open={cheatSheetOpen}
        onClose={() => setCheatSheetOpen(false)}
        maxWidthClass="max-w-2xl"
        title="Interview Cheat Sheet"
        subtitle={`${companyName} • ${benchmark?.role_title || defaultRoleTitle || "Interview Prep"}`}
      >
        <div className="space-y-4 text-xs text-slate-700">
          {/* Selectable Round Pills */}
          <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-3">
            {roundSheets.map((rs, idx) => {
              const active = idx === selectedRoundIdx;
              return (
                <button
                  key={rs.roundTitle}
                  type="button"
                  onClick={() => setSelectedRoundIdx(idx)}
                  className={`rounded-xl px-3 py-1.5 text-[11px] font-semibold transition ${
                    active
                      ? "bg-indigo-600 text-white shadow-xs"
                      : "bg-slate-100 text-slate-700 hover:bg-indigo-50 hover:text-indigo-700"
                  }`}
                >
                  {idx + 1}. {rs.roundTitle}
                </button>
              );
            })}
          </div>

          {activeSheet && (
            <div className="space-y-4">
              <div className="rounded-xl border border-indigo-100 bg-indigo-50/50 px-3.5 py-2.5">
                <div className="font-heading text-sm font-bold text-indigo-950">
                  Round {selectedRoundIdx + 1}: {activeSheet.roundTitle}
                </div>
                <p className="mt-0.5 text-[11px] text-indigo-800/80">
                  Focus: {activeSheet.focus}
                </p>
              </div>

              <div>
                <div className="mb-1.5 flex items-center justify-between gap-2 text-[11px] font-bold tracking-wider text-slate-500 uppercase">
                  <span className="flex items-center gap-1.5">
                    <HelpCircle className="h-3.5 w-3.5 text-indigo-600" />
                    Expected Questions for This Round
                  </span>
                  <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-indigo-700 normal-case">
                    {activeSheet.expectedQuestions.length} questions
                  </span>
                </div>
                <ul className="max-h-[42vh] space-y-1.5 overflow-y-auto pr-1">
                  {activeSheet.expectedQuestions.map((q, i) => (
                    <li
                      key={i}
                      className="flex items-start gap-2 rounded-lg border border-slate-200/80 bg-white px-3 py-2"
                    >
                      <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-indigo-100 font-mono text-[10px] font-bold text-indigo-700">
                        {i + 1}
                      </span>
                      <span className="leading-relaxed text-slate-800">{q}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div>
                <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold tracking-wider text-slate-500 uppercase">
                  <BookOpen className="h-3.5 w-3.5 text-emerald-600" />
                  How to Prepare &amp; Answer
                </div>
                <ul className="space-y-1.5">
                  {activeSheet.prepGuide.map((tip, i) => (
                    <li
                      key={i}
                      className="flex items-start gap-2 rounded-lg border border-emerald-100 bg-emerald-50/50 px-3 py-2"
                    >
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                      <span className="leading-relaxed text-slate-700">{tip}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="rounded-xl border border-slate-200/80 bg-slate-50 p-3">
                <div className="mb-1.5 text-[10px] font-bold tracking-wider text-slate-500 uppercase">
                  Explore Real {companyName} Questions On
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {cheatData.externalLinks.map((lnk) => (
                    <a
                      key={lnk.site}
                      href={lnk.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 transition hover:border-indigo-300 hover:text-indigo-700"
                    >
                      {lnk.label}
                      <ExternalLink className="h-3 w-3 opacity-70" />
                    </a>
                  ))}
                </div>
              </div>
            </div>
          )}

          <div className="flex items-center justify-between border-t border-slate-100 pt-3">
            <div className="flex gap-2">
              <button
                type="button"
                disabled={selectedRoundIdx === 0}
                onClick={() => setSelectedRoundIdx((i) => Math.max(0, i - 1))}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                ← Previous Round
              </button>
              <button
                type="button"
                disabled={selectedRoundIdx >= roundSheets.length - 1}
                onClick={() =>
                  setSelectedRoundIdx((i) => Math.min(roundSheets.length - 1, i + 1))
                }
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                Next Round →
              </button>
            </div>
            <button
              type="button"
              onClick={() => setCheatSheetOpen(false)}
              className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              Close
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
