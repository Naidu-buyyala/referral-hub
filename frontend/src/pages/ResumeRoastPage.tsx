import { useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Copy,
  FileWarning,
  Loader2,
  Share2,
  ShieldAlert,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { apiUrl } from "../services/apiBase";
import { Badge, Card, useToast } from "../components/ui";

interface RoastResult {
  overall_score: number;
  fit_label: string;
  page_count: number;
  is_scanned_pdf: boolean;
  is_multi_column: boolean;
  layout_warnings: string[];
  top_3_red_flags: string[];
  missing_section_alerts: string[];
  detected_sections: string[];
  detected_skills: string[];
  quantified_metrics_count: number;
  share_summary: string;
}

interface ResumeRoastPageProps {
  onNavigate: (path: string) => void;
}

export default function ResumeRoastPage({ onNavigate }: ResumeRoastPageProps) {
  const { pushToast } = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [jd, setJd] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<RoastResult | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) {
      setError("Please select a PDF resume first.");
      return;
    }
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const form = new FormData();
      form.append("file", file);
      if (jd.trim()) form.append("job_description", jd.trim());
      const res = await fetch(apiUrl("/api/v1/public/resume-roast"), {
        method: "POST",
        body: form,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || "Could not analyze resume.");
      }
      setResult(data as RoastResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to analyze PDF.");
    } finally {
      setLoading(false);
    }
  }

  function handleCopyShare() {
    if (!result) return;
    navigator.clipboard?.writeText(result.share_summary);
    pushToast({ type: "success", title: "Copied!", description: "Scorecard text copied to clipboard." });
  }

  function handleWhatsAppShare() {
    if (!result) return;
    window.open(
      `https://wa.me/?text=${encodeURIComponent(result.share_summary)}`,
      "_blank",
      "noopener,noreferrer"
    );
  }

  const scoreColor =
    !result
      ? "text-slate-900"
      : result.overall_score >= 80
      ? "text-emerald-600"
      : result.overall_score >= 60
      ? "text-amber-600"
      : "text-rose-600";

  return (
    <div className="mx-auto max-w-4xl px-4 py-10">
      <div className="mb-8 text-center">
        <Badge variant="indigo">Free · No Login Required · Zero Data Stored</Badge>
        <h1 className="mt-3 text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl">
          Instant ATS Resume Roast
        </h1>
        <p className="mx-auto mt-2 max-w-2xl text-sm text-slate-600">
          Upload your PDF to catch 2-column traps, scanned image PDFs, missing sections, and weak metrics before applying. Your file is parsed strictly in memory and deleted immediately.
        </p>
      </div>

      <Card className="p-6">
        <form onSubmit={handleSubmit} className="space-y-5">
          <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 px-6 py-8 text-center transition hover:border-indigo-400 hover:bg-indigo-50/40">
            <UploadCloud className="h-9 w-9 text-indigo-500" />
            <span className="mt-2 text-sm font-semibold text-slate-800">
              {file ? file.name : "Drop your PDF resume here or click to browse"}
            </span>
            <span className="mt-1 text-xs text-slate-500">PDF only · max 5 MB · never stored</span>
            <input
              type="file"
              accept="application/pdf,.pdf"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>

          <div>
            <label className="mb-1.5 block text-xs font-semibold text-slate-700">
              Optional: Paste a target Job Description (for strict skill-overlap scoring)
            </label>
            <textarea
              value={jd}
              onChange={(e) => setJd(e.target.value)}
              rows={3}
              placeholder="Paste role responsibilities or required skills..."
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading || !file}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:opacity-50"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Analyzing PDF layout & ATS score...
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" />
                Roast My Resume (Free)
              </>
            )}
          </button>
        </form>
      </Card>

      {result && (
        <div className="mt-8 space-y-5">
          <Card className="p-6">
            <div className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Honest ATS Readiness Score
                </p>
                <div className="mt-1 flex items-baseline gap-3">
                  <span className={`text-5xl font-extrabold ${scoreColor}`}>
                    {result.overall_score}
                    <span className="text-2xl text-slate-400">/100</span>
                  </span>
                  <Badge variant={result.overall_score >= 80 ? "emerald" : result.overall_score >= 60 ? "amber" : "rose"}>
                    {result.fit_label}
                  </Badge>
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  {result.page_count} page(s) · {result.quantified_metrics_count} quantified metric(s) detected · {result.detected_skills.length} skill(s) extracted
                </p>
              </div>

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={handleCopyShare}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <Copy className="h-3.5 w-3.5" />
                  Copy Link
                </button>
                <button
                  type="button"
                  onClick={handleWhatsAppShare}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  <Share2 className="h-3.5 w-3.5" />
                  Share on WhatsApp
                </button>
              </div>
            </div>
          </Card>

          {result.layout_warnings.length > 0 && (
            <Card className="border-amber-200 bg-amber-50/70 p-5">
              <div className="flex items-center gap-2 text-sm font-bold text-amber-900">
                <FileWarning className="h-4 w-4 text-amber-600" />
                PDF Layout & Parser Warnings
              </div>
              <ul className="mt-2.5 space-y-2 text-sm text-amber-900">
                {result.layout_warnings.map((w, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                    <span>{w}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <div className="grid gap-5 md:grid-cols-2">
            <Card className="p-5">
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <ShieldAlert className="h-4 w-4 text-rose-500" />
                Top 3 Red Flags
              </h3>
              <ul className="mt-3 space-y-2 text-sm text-slate-700">
                {result.top_3_red_flags.map((flag, i) => (
                  <li key={i} className="rounded-lg bg-rose-50/70 px-3 py-2 text-rose-800">
                    {flag}
                  </li>
                ))}
              </ul>
            </Card>

            <Card className="p-5">
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                Sections & Missing Alerts
              </h3>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {result.detected_sections.map((s) => (
                  <Badge key={s} variant="emerald">✓ {s}</Badge>
                ))}
              </div>
              {result.missing_section_alerts.length > 0 && (
                <ul className="mt-3 space-y-1.5 text-xs text-slate-600">
                  {result.missing_section_alerts.map((m, i) => (
                    <li key={i}>• {m}</li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          <Card className="border-indigo-200 bg-gradient-to-r from-indigo-600 to-violet-600 p-6 text-white">
            <div className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-indigo-100">
                  One-Time UPI Payment · No Auto-Renew
                </p>
                <h3 className="mt-1 text-lg font-bold">
                  Fix these gaps with a 30-Day Job Hunt Pass — ₹49
                </h3>
                <p className="mt-1 text-xs text-indigo-100">
                  Unlock 3 ATS-safe templates, 1-click green-highlighted fixes, and tailored job resumes.
                </p>
              </div>
              <button
                type="button"
                onClick={() => onNavigate("/register")}
                className="inline-flex shrink-0 items-center gap-2 rounded-xl bg-white px-5 py-2.5 text-sm font-bold text-indigo-700 shadow-sm hover:bg-indigo-50"
              >
                Get Started
                <ArrowRight className="h-4 w-4" />
              </button>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
