import { useEffect, useState } from "react";
import { Loader2, Lock, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { Modal, useToast } from "./ui";
import { useAuth } from "../context/AuthContext";
import type { CompanyInsightOut, InterviewRoundItem } from "../types/job";

const INDIA_CITIES = [
  "Bengaluru",
  "Hyderabad",
  "Pune",
  "Chennai",
  "Gurugram",
  "Noida",
  "Mumbai",
  "Delhi",
  "Kolkata",
  "Remote",
] as const;

const OUTCOMES = [
  "Offer Received",
  "Rejected",
  "In Progress",
  "Salary Benchmark Only",
] as const;

const DIFFICULTIES = ["Easy", "Medium", "Hard"] as const;

const QUICK_ROUND_PRESETS = [
  "Online Assessment",
  "DSA / Coding",
  "System Design (HLD/LLD)",
  "Hiring Manager",
  "HR / Culture",
];

interface SubmitCompanyInsightModalProps {
  open: boolean;
  onClose: () => void;
  companyId: string;
  companyName: string;
  defaultRoleTitle?: string;
  defaultLocation?: string;
  defaultExperienceYears?: number | null;
  onSubmitted?: (created: CompanyInsightOut) => void;
}

export default function SubmitCompanyInsightModal({
  open,
  onClose,
  companyId,
  companyName,
  defaultRoleTitle = "",
  defaultLocation = "Bengaluru",
  defaultExperienceYears = null,
  onSubmitted,
}: SubmitCompanyInsightModalProps) {
  const { authFetch } = useAuth();
  const { pushToast } = useToast();

  const [roleTitle, setRoleTitle] = useState(defaultRoleTitle);
  const [experienceYears, setExperienceYears] = useState<string>(
    defaultExperienceYears !== null && defaultExperienceYears !== undefined
      ? String(defaultExperienceYears)
      : "3"
  );
  const [location, setLocation] = useState(defaultLocation || "Bengaluru");
  const [outcome, setOutcome] = useState<(typeof OUTCOMES)[number]>("Offer Received");
  const [difficulty, setDifficulty] = useState<(typeof DIFFICULTIES)[number]>("Medium");
  const [rounds, setRounds] = useState<InterviewRoundItem[]>([
    { round: "Online Assessment", topics: "" },
  ]);
  const [baseCtc, setBaseCtc] = useState("");
  const [totalCtc, setTotalCtc] = useState("");
  const [tips, setTips] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    setRoleTitle(defaultRoleTitle || "");
    const normalizedCity = INDIA_CITIES.find(
      (c) => defaultLocation?.toLowerCase().includes(c.toLowerCase())
    );
    setLocation(normalizedCity || "Bengaluru");
    setExperienceYears(
      defaultExperienceYears !== null && defaultExperienceYears !== undefined
        ? String(defaultExperienceYears)
        : "3"
    );
    setOutcome("Offer Received");
    setDifficulty("Medium");
    setRounds([{ round: "Online Assessment", topics: "" }]);
    setBaseCtc("");
    setTotalCtc("");
    setTips("");
  }, [open, companyId, defaultRoleTitle, defaultLocation, defaultExperienceYears]);

  function addRoundRow(presetTitle = "") {
    if (rounds.length >= 10) return;
    setRounds((prev) => [...prev, { round: presetTitle, topics: "" }]);
  }

  function updateRoundRow(idx: number, field: keyof InterviewRoundItem, value: string) {
    setRounds((prev) =>
      prev.map((row, i) => (i === idx ? { ...row, [field]: value } : row))
    );
  }

  function removeRoundRow(idx: number) {
    setRounds((prev) => prev.filter((_, i) => i !== idx));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const expNum = Math.max(0, Math.min(30, Number.parseInt(experienceYears || "0", 10) || 0));
    const validRounds = rounds
      .map((r) => ({ round: r.round.trim(), topics: r.topics.trim() }))
      .filter((r) => r.round.length > 0 && r.topics.length > 0);

    if (outcome !== "Salary Benchmark Only" && validRounds.length === 0 && !tips.trim()) {
      pushToast({
        type: "error",
        title: "Add interview details",
        description: "Include at least one round summary or preparation tips.",
      });
      return;
    }

    const parsedBase = baseCtc.trim() ? Number.parseFloat(baseCtc) : null;
    const parsedTotal = totalCtc.trim() ? Number.parseFloat(totalCtc) : null;
    if (
      parsedBase !== null &&
      parsedTotal !== null &&
      !Number.isNaN(parsedBase) &&
      !Number.isNaN(parsedTotal) &&
      parsedTotal < parsedBase
    ) {
      pushToast({
        type: "error",
        title: "Invalid CTC breakdown",
        description: "Total CTC (LPA) must be greater than or equal to Base CTC.",
      });
      return;
    }

    setSubmitting(true);
    try {
      const res = await authFetch(`/api/v1/companies/${companyId}/insights`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          role_title: roleTitle.trim(),
          experience_years: expNum,
          location,
          interview_outcome: outcome,
          difficulty,
          rounds_summary: validRounds,
          interview_tips: tips.trim(),
          base_ctc_lpa: parsedBase,
          total_ctc_lpa: parsedTotal,
        }),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(json?.detail || "Could not submit insight");
      }
      pushToast({
        type: "success",
        title: "Anonymous Insight Published",
        description: `Published cleanly under "${(json as CompanyInsightOut).contributor_badge}".`,
      });
      onSubmitted?.(json as CompanyInsightOut);
      onClose();
    } catch (err) {
      pushToast({
        type: "error",
        title: "Submission failed",
        description: err instanceof Error ? err.message : "Could not submit insight",
      });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => !submitting && onClose()}
      title={`Share Anonymous Experience / CTC — ${companyName}`}
      subtitle="Help candidates prepare with real interview rounds and transparent INR compensation."
      maxWidthClass="max-w-2xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="flex items-start gap-2.5 rounded-2xl border border-emerald-200 bg-emerald-50/90 px-3.5 py-3 text-xs text-emerald-950">
          <Lock className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
          <div>
            <span className="font-bold">100% Anonymous</span> — Your name and email are
            never stored or shown publicly. Posts appear as{" "}
            <span className="font-semibold">
              &lsquo;Verified {companyName} Employee&rsquo;
            </span>{" "}
            or <span className="font-semibold">&lsquo;Anonymous Candidate&rsquo;</span>.
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <label className="block text-xs font-bold text-slate-700">
              Role Title *
            </label>
            <input
              type="text"
              required
              value={roleTitle}
              onChange={(e) => setRoleTitle(e.target.value)}
              placeholder="e.g. SDE-2 (Backend), Data Engineer"
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700">
              Experience (Min yrs) *
            </label>
            <div className="relative mt-1">
              <input
                type="number"
                min={0}
                max={30}
                required
                value={experienceYears}
                onChange={(e) => setExperienceYears(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pr-12 pl-3 font-mono text-sm tabular-nums focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
              <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 font-mono text-xs font-semibold text-slate-500">
                + yrs
              </span>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div>
            <label className="block text-xs font-bold text-slate-700">
              City / Location *
            </label>
            <select
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
            >
              {INDIA_CITIES.map((city) => (
                <option key={city} value={city}>
                  {city}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700">
              Interview Outcome *
            </label>
            <select
              value={outcome}
              onChange={(e) => setOutcome(e.target.value as (typeof OUTCOMES)[number])}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
            >
              {OUTCOMES.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700">
              Difficulty *
            </label>
            <div className="mt-1 grid grid-cols-3 gap-1.5">
              {DIFFICULTIES.map((lvl) => (
                <button
                  key={lvl}
                  type="button"
                  onClick={() => setDifficulty(lvl)}
                  className={`rounded-xl border px-2 py-2 text-xs font-semibold transition ${
                    difficulty === lvl
                      ? lvl === "Easy"
                        ? "border-emerald-600 bg-emerald-600 text-white"
                        : lvl === "Hard"
                          ? "border-rose-600 bg-rose-600 text-white"
                          : "border-indigo-600 bg-indigo-600 text-white"
                      : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  {lvl}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Optional Compensation */}
        <div className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200/80 bg-slate-50/70 p-3 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-bold text-slate-700">
              Fixed Base CTC (INR LPA, Optional)
            </label>
            <input
              type="number"
              step="0.5"
              min={0}
              max={300}
              value={baseCtc}
              onChange={(e) => setBaseCtc(e.target.value)}
              placeholder="e.g. 28.0"
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 font-mono text-sm tabular-nums focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-xs font-bold text-slate-700">
              Total 1st-Year CTC (INR LPA, Optional)
            </label>
            <input
              type="number"
              step="0.5"
              min={0}
              max={500}
              value={totalCtc}
              onChange={(e) => setTotalCtc(e.target.value)}
              placeholder="e.g. 42.5"
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 font-mono text-sm tabular-nums focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        {/* Dynamic Round Builder */}
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="text-xs font-bold text-slate-700">
              Interview Rounds Breakdown
            </label>
            <button
              type="button"
              onClick={() => addRoundRow("")}
              className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
            >
              <Plus className="h-3 w-3" />
              Add Round
            </button>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {QUICK_ROUND_PRESETS.map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => addRoundRow(preset)}
                className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:border-indigo-300 hover:text-indigo-700"
              >
                + {preset}
              </button>
            ))}
          </div>

          <div className="space-y-2">
            {rounds.map((row, idx) => (
              <div
                key={idx}
                className="grid grid-cols-1 gap-2 rounded-xl border border-slate-200 bg-white p-2.5 sm:grid-cols-12"
              >
                <input
                  type="text"
                  value={row.round}
                  onChange={(e) => updateRoundRow(idx, "round", e.target.value)}
                  placeholder="Round name (e.g. System Design HLD)"
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium focus:border-indigo-500 focus:bg-white focus:outline-none sm:col-span-4"
                />
                <input
                  type="text"
                  value={row.topics}
                  onChange={(e) => updateRoundRow(idx, "topics", e.target.value)}
                  placeholder="Topics & questions asked (e.g. Rate limiter + distributed cache)"
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:bg-white focus:outline-none sm:col-span-7"
                />
                <button
                  type="button"
                  onClick={() => removeRoundRow(idx)}
                  disabled={rounds.length <= 1 && outcome !== "Salary Benchmark Only"}
                  className="inline-flex items-center justify-center rounded-lg border border-slate-200 px-2 py-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-40 sm:col-span-1"
                  title="Remove round"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        </div>

        <div>
          <label className="block text-xs font-bold text-slate-700">
            Preparation Advice &amp; Key Questions Asked
          </label>
          <textarea
            rows={3}
            value={tips}
            onChange={(e) => setTips(e.target.value)}
            placeholder="Share what interviewers emphasized, preparation focus areas, or negotiation notes..."
            className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
          />
        </div>

        <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 pt-4">
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-60"
          >
            {submitting ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ShieldCheck className="h-3.5 w-3.5" />
            )}
            Publish Anonymously
          </button>
        </div>
      </form>
    </Modal>
  );
}
