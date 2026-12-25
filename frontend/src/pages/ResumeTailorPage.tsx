import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  Loader2,
  RotateCcw,
  Send,
  Sparkles,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { Badge, Card, useToast } from "../components/ui";
import ProUpgradeModal from "../components/ProUpgradeModal";

type TemplateId = "classic" | "modern" | "market";

interface ResumeContact {
  full_name?: string;
  email?: string;
  phone?: string;
  location?: string;
  linkedin_url?: string;
  github_url?: string;
}

interface ExperienceEntry {
  title: string;
  company: string;
  dates: string;
  location: string;
  bullets: string[];
}

interface SkillGroup {
  category: string;
  items: string[];
}

interface ProjectEntry {
  name: string;
  tech_stack?: string;
  bullets: string[];
}

interface EducationEntry {
  institution: string;
  degree?: string;
  dates?: string;
  grade?: string;
}

interface CertificationEntry {
  name: string;
  details?: string;
}

interface CustomSection {
  title: string;
  items: string[];
}

interface TailorSuggestion {
  id: string;
  kind: "bullet" | "skill" | "summary" | "reorder" | "skills_reorder" | "project_reorder";
  section?: "summary" | "skills" | "experience" | "projects";
  estimated_points?: number;
  target_label: string;
  current_text: string;
  suggested_text: string;
  suggested_skill_groups?: SkillGroup[];
  reason: string;
  skill?: string;
  exp_index?: number;
  bullet_index?: number;
  project_index?: number;
  applied?: boolean;
}

interface TailorData {
  id: string;
  job_id: string;
  external_job_id?: string;
  job_title: string;
  company_name: string;
  job_description: string;
  base_score: number;
  tailored_score: number;
  template_id?: TemplateId;
  matched_keywords: string[];
  missing_keywords: string[];
  why_you_pass: string[];
  watch_out_for: string[];
  suggestions?: TailorSuggestion[];
  roadmap_to_95?: {
    id?: string;
    kind?: "roadmap_skills" | "roadmap_project" | "roadmap_bullet" | "roadmap_summary" | "roadmap_info";
    section: string;
    impact: string;
    title: string;
    detail: string;
    skills_to_add?: string[];
    draft_project?: ProjectEntry;
    draft_bullet?: string;
    draft_summary?: string;
    estimated_points?: number;
    applied?: boolean;
  }[];
  tailored_sections: {
    contact?: ResumeContact;
    full_name?: string;
    email?: string;
    phone?: string;
    location?: string;
    linkedin_url?: string;
    summary?: string;
    skills?: (string | SkillGroup)[];
    skills_flat?: string[];
    experience?: ExperienceEntry[];
    projects?: ProjectEntry[];
    education?: EducationEntry[];
    certifications?: CertificationEntry[];
    custom_sections?: CustomSection[];
    experience_bullets?: string[];
  };
  master_text?: string;
  interview_prep?: InterviewPrepData | null;
}

interface InterviewPrepData {
  questions: { question: string; focus: string }[];
  self_intro_60s: string;
  project_deep_dive_2m: string;
  ctc_notice_script: string;
}

interface ResumeTailorPageProps {
  jobId: string;
  onBack: () => void;
  onAttachToCheckout: (
    jobId: string,
    jobResumeId: string,
    companyName?: string,
    externalJobId?: string
  ) => void;
}

const PROGRAMMING_LANGUAGES = new Set([
  "java", "python", "javascript", "typescript", "go", "golang", "c", "c++", "c#",
  "sql", "kotlin", "swift", "ruby", "rust", "php", "scala", "r", "bash", "shell", "html", "css",
]);
const FRAMEWORK_RE = /\b(spring|react|angular|vue|next\.?js|node\.?js|express|fastapi|django|flask|\.net|hibernate|pytorch|tensorflow|spark|pyspark|langchain|langgraph|tailwind|redux)\b/i;
const DB_RE = /\b(postgres|postgresql|mysql|mongodb|redis|oracle|dynamodb|snowflake|cassandra|elasticsearch|bigquery|sqlite|mariadb|neo4j)\b/i;
const CLOUD_DEVOPS_RE = /\b(aws|azure|gcp|docker|kubernetes|k8s|terraform|jenkins|git|github|gitlab|ci\/cd|linux|prometheus|grafana|datadog|splunk|opentelemetry|aks|eks|gke|coralogix)\b/i;
const MESSAGING_API_RE = /\b(kafka|rabbitmq|sqs|sns|pub\/sub|rest|restful|graphql|grpc|webhook|twilio|sendgrid|api)\b/i;

function insertSkillsIntoMatchingCategories(groups: SkillGroup[], toAdd: string[]): SkillGroup[] {
  const next = groups.map((g) => ({ category: g.category, items: [...g.items] }));
  const allExisting = new Set(
    next.flatMap((g) => g.items.map((x) => x.trim().toLowerCase()))
  );

  const findGroupIdx = (re: RegExp) =>
    next.findIndex((g) => re.test(g.category || ""));

  const ensureGroup = (matchRe: RegExp, fallbackTitle: string): number => {
    const found = findGroupIdx(matchRe);
    if (found >= 0) return found;
    next.push({ category: fallbackTitle, items: [] });
    return next.length - 1;
  };

  for (const rawSkill of toAdd) {
    const skill = rawSkill.trim();
    if (!skill) continue;
    const low = skill.toLowerCase();
    if (allExisting.has(low)) continue;
    allExisting.add(low);

    let targetIdx: number;
    if (PROGRAMMING_LANGUAGES.has(low)) {
      targetIdx = ensureGroup(/language/i, "Languages");
    } else if (FRAMEWORK_RE.test(skill)) {
      targetIdx = ensureGroup(/framework|librar/i, "Frameworks");
    } else if (DB_RE.test(skill)) {
      targetIdx = ensureGroup(/database|\bdb\b|storage/i, "Databases");
    } else if (CLOUD_DEVOPS_RE.test(skill)) {
      targetIdx = ensureGroup(/cloud|devops|infra|tool/i, "DevOps & Cloud");
    } else if (MESSAGING_API_RE.test(skill)) {
      targetIdx = ensureGroup(/messag|integrat|api/i, "Messaging & Integration");
    } else if (/\b(cybersecurity|security|secops|siem|soc|owasp|iam)\b/i.test(skill)) {
      targetIdx = ensureGroup(/security/i, "Security");
    } else if (/\b(analytics|data\s+science|machine\s+learning|\bml\b|\bai\b|\bllm\b|\bnlp\b|\brag\b|genai)\b/i.test(skill)) {
      targetIdx = ensureGroup(/analytics|data\s+science|\bai\b|\bml\b/i, "AI & Analytics");
    } else {
      // Never put unrelated domains under "Languages" or "Methodologies" — create a dedicated category if none exists.
      targetIdx = ensureGroup(/domain|competenc|specialt|additional\s+skills/i, "Domains & Tools");
    }
    next[targetIdx].items = [...next[targetIdx].items, skill];
  }
  return next;
}

const TEMPLATES: { id: TemplateId; label: string }[] = [
  { id: "market", label: "Top Market (FAANG)" },
  { id: "classic", label: "Classic ATS" },
  { id: "modern", label: "Modern Tech" },
];

export default function ResumeTailorPage({
  jobId,
  onBack,
  onAttachToCheckout,
}: ResumeTailorPageProps) {
  const { authFetch } = useAuth();
  const { pushToast } = useToast();

  const [data, setData] = useState<TailorData | null>(null);
  // Default to Live Editable A4 Paper Canvas so users can click & edit right inside the resume view
  const [viewMode] = useState<"canvas" | "preview" | "interview">("canvas");
  const [templateId, setTemplateId] = useState<TemplateId>("classic");
  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);
  const [loadingPdf, setLoadingPdf] = useState(false);
  const [showHighlights, setShowHighlights] = useState(true);

  const [summary, setSummary] = useState("");
  const [masterNorm, setMasterNorm] = useState("");
  const [skillGroups, setSkillGroups] = useState<SkillGroup[]>([]);
  const [experienceEntries, setExperienceEntries] = useState<ExperienceEntry[]>([]);
  const [projectEntries, setProjectEntries] = useState<ProjectEntry[]>([]);
  const [educationEntries, setEducationEntries] = useState<EducationEntry[]>([]);
  const [certificationEntries, setCertificationEntries] = useState<CertificationEntry[]>([]);
  const [customSections, setCustomSections] = useState<CustomSection[]>([]);
  const [newSecType, setNewSecType] = useState<"projects" | "education" | "certifications" | "experience" | "other">("education");
  const [newSecCustomTitle, setNewSecCustomTitle] = useState("");
  const [newSecField1, setNewSecField1] = useState("");
  const [newSecField2, setNewSecField2] = useState("");
  const [newSecField3, setNewSecField3] = useState("");
  const [newSecBullets, setNewSecBullets] = useState("");
  const [skillsHighlighted, setSkillsHighlighted] = useState(false);
  const [summaryHighlighted, setSummaryHighlighted] = useState(false);
  const [highlightedBullets, setHighlightedBullets] = useState<Record<string, "updated" | "moved">>({});
  const [highlightedProjects, setHighlightedProjects] = useState<Record<string, boolean>>({});

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [prep, setPrep] = useState<InterviewPrepData | null>(null);
  const [loadingPrep] = useState(false);
  const [appliedFixes, setAppliedFixes] = useState<Record<string, boolean>>({});
  const [appliedSnapshots, setAppliedSnapshots] = useState<
    Record<
      string,
      {
        summary: string;
        skillGroups: SkillGroup[];
        experienceEntries: ExperienceEntry[];
        projectEntries: ProjectEntry[];
      }
    >
  >({});
  const [initialSnapshot, setInitialSnapshot] = useState<{
    summary: string;
    skillGroups: SkillGroup[];
    experienceEntries: ExperienceEntry[];
    projectEntries: ProjectEntry[];
  } | null>(null);
  const [proModalOpen, setProModalOpen] = useState(false);
  const [teaser, setTeaser] = useState<{ score: number; count: number } | null>(null);

  const refreshPdfBlob = useCallback(
    async (resumeId: string, tpl: TemplateId, hl = showHighlights) => {
      if (!resumeId) {
        setPdfBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return null;
        });
        return;
      }
      setLoadingPdf(true);
      try {
        const res = await authFetch(
          `/api/v1/job-resumes/${resumeId}/pdf?template=${tpl}&inline=true&highlight=${hl}&t=${Date.now()}`
        );
        if (!res.ok) throw new Error("PDF preview failed");
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        setPdfBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return url;
        });
      } catch {
        pushToast({ type: "error", title: "Could not load PDF preview" });
      } finally {
        setLoadingPdf(false);
      }
    },
    [authFetch, pushToast, showHighlights]
  );

  useEffect(() => {
    return () => {
      if (pdfBlobUrl) URL.revokeObjectURL(pdfBlobUrl);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const hydrateFromData = useCallback((d: TailorData) => {
    setData(d);
    const activeTpl: TemplateId =
      d.template_id && ["classic", "modern", "market"].includes(d.template_id)
        ? d.template_id
        : "classic";
    setTemplateId(activeTpl);
    const sum = d.tailored_sections.summary || "";
    setSummary(sum);
    if (d.master_text !== undefined) {
      setMasterNorm(d.master_text.toLowerCase().replace(/\s+/g, " ").trim());
    }

    const rawSkills = d.tailored_sections.skills || [];
    const groups: SkillGroup[] =
      rawSkills.length > 0 && typeof rawSkills[0] === "object"
        ? (rawSkills as SkillGroup[]).map((g) => ({
            category: g.category,
            items: [...(g.items || [])],
          }))
        : rawSkills.length > 0
          ? [{ category: "Skills", items: rawSkills.map(String) }]
          : [];
    setSkillGroups(groups);

    const exps = (d.tailored_sections.experience || []).map((e) => ({
      ...e,
      bullets: [...(e.bullets || [])],
    }));
    setExperienceEntries(exps);

    const projs = (d.tailored_sections.projects || []).map((p) => ({
      ...p,
      bullets: [...(p.bullets || [])],
    }));
    setProjectEntries(projs);
    setEducationEntries((d.tailored_sections.education || []).map((e) => ({ ...e })));
    setCertificationEntries((d.tailored_sections.certifications || []).map((c) => ({ ...c })));
    setCustomSections(
      (d.tailored_sections.custom_sections || []).map((cs) => ({
        title: cs.title,
        items: [...(cs.items || [])],
      }))
    );

    setInitialSnapshot((prev) =>
      prev ?? {
        summary: sum,
        skillGroups: groups.map((g) => ({ category: g.category, items: [...g.items] })),
        experienceEntries: exps.map((e) => ({ ...e, bullets: [...e.bullets] })),
        projectEntries: projs.map((p) => ({ ...p, bullets: [...p.bullets] })),
      }
    );
    setExactLiveScore(d.tailored_score);
    // Hydrate persisted applied states so per-box Revert survives page refresh!
    const initAppliedFix: Record<string, boolean> = {};
    for (const s of d.suggestions || []) {
      if (s.applied) initAppliedFix[s.id] = true;
    }
    setAppliedFixes(initAppliedFix);
    const initAppliedRm: Record<string, boolean> = {};
    for (const st of d.roadmap_to_95 || []) {
      if (st.applied) initAppliedRm[st.id || st.title] = true;
    }
    setAppliedRoadmap(initAppliedRm);

    if (d.interview_prep?.questions?.length) {
      setPrep(d.interview_prep);
    }
    return activeTpl;
  }, []);

  const loadTailored = useCallback(async () => {
    setLoading(true);
    try {
      const scoreRes = await authFetch(`/api/v1/jobs/${jobId}/resume-score`);
      if (scoreRes.ok) {
        const sc = await scoreRes.json();
        if (sc.locked) {
          setTeaser({ score: sc.score, count: sc.missing_keyword_count });
          setProModalOpen(true);
          setLoading(false);
          return;
        }
      }

      const res = await authFetch(`/api/v1/jobs/${jobId}/tailor-resume`, {
        method: "POST",
      });
      if (res.status === 402) {
        setProModalOpen(true);
        setLoading(false);
        return;
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || "Could not tailor resume.");
      }
      const d: TailorData = await res.json();
      const activeTpl = hydrateFromData(d);
      await refreshPdfBlob(d.id, activeTpl);
    } catch (err) {
      pushToast({
        type: "error",
        title: "Tailor Error",
        description: err instanceof Error ? err.message : "Failed to load tailor editor.",
      });
    } finally {
      setLoading(false);
    }
  }, [authFetch, jobId, pushToast, hydrateFromData, refreshPdfBlob]);

  useEffect(() => {
    loadTailored();
  }, [loadTailored]);

  async function handleSelectTemplate(tpl: TemplateId) {
    setTemplateId(tpl);
    if (data && viewMode === "preview") {
      await refreshPdfBlob(data.id, tpl);
    }
  }

  async function handleSaveEdits() {
    if (!data) return;
    setSaving(true);
    try {
      const flatSkills = skillGroups.flatMap((g) => g.items);
      const res = await authFetch(`/api/v1/jobs/${jobId}/tailor-resume`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          summary,
          skills: flatSkills,
          skill_groups: skillGroups,
          experience: experienceEntries,
          experience_bullets: experienceEntries.flatMap((e) => e.bullets),
          projects: projectEntries,
          education: educationEntries,
          certifications: certificationEntries,
          custom_sections: customSections,
          template_id: templateId,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || "Save failed");
      }
      const updated: TailorData = await res.json();
      hydrateFromData(updated);
      // Keep the persisted applied flags computed by hydrateFromData(updated); clear only in-memory snapshots & preview highlights.
      setAppliedSnapshots({});
      setRoadmapSnapshots({});
      setSummaryHighlighted(false);
      setSkillsHighlighted(false);
      setHighlightedBullets({});
      setHighlightedProjects({});
      setSavedAsDefault(false);
      await refreshPdfBlob(updated.id, templateId);
      pushToast({
        type: "success",
        title: "Saved & Re-Scored",
        description: `Tailored Score: ${updated.tailored_score}% (${TEMPLATES.find((t) => t.id === templateId)?.label})`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Could not save edits",
        description: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleDownloadPdf() {
    if (!data) return;
    try {
      const res = await authFetch(
        `/api/v1/job-resumes/${data.id}/pdf?template=${templateId}`
      );
      if (!res.ok) throw new Error("PDF generation failed");
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ReferHub_${data.company_name}_${templateId}.pdf`.replace(/\s+/g, "_");
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch {
      pushToast({ type: "error", title: "PDF Export Failed" });
    }
  }

  function handleApplySuggestion(s: TailorSuggestion) {
    // Save exact pre-fix snapshot so the user can revert this specific fix cleanly
    setAppliedSnapshots((prev) => ({
      ...prev,
      [s.id]: {
        summary,
        skillGroups: skillGroups.map((g) => ({ category: g.category, items: [...g.items] })),
        experienceEntries: experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] })),
        projectEntries: projectEntries.map((p) => ({ ...p, bullets: [...p.bullets] })),
      },
    }));

    if (s.kind === "summary") {
      setSummary(s.suggested_text);
      setSummaryHighlighted(true);
    } else if (s.kind === "skills_reorder" && s.suggested_skill_groups) {
      setSkillGroups(
        s.suggested_skill_groups.map((g) => ({ category: g.category, items: [...g.items] }))
      );
      setSkillsHighlighted(true);
    } else if (s.kind === "project_reorder" && s.project_index !== undefined) {
      const fromIdx = s.project_index;
      setProjectEntries((prev) => {
        if (fromIdx < 0 || fromIdx >= prev.length) return prev;
        const copy = [...prev];
        const [promoted] = copy.splice(fromIdx, 1);
        copy.unshift(promoted);
        setHighlightedProjects((hp) => ({ ...hp, [promoted.name]: true }));
        return copy;
      });
    } else if (s.kind === "reorder" && s.exp_index !== undefined && s.bullet_index !== undefined) {
      const fromIdx = s.bullet_index;
      const expIdx = s.exp_index;
      setExperienceEntries((prev) =>
        prev.map((entry, ei) => {
          if (ei !== expIdx || fromIdx < 0 || fromIdx >= entry.bullets.length) {
            return entry;
          }
          const copy = [...entry.bullets];
          const [promoted] = copy.splice(fromIdx, 1);
          copy.unshift(promoted);
          return { ...entry, bullets: copy };
        })
      );
      setHighlightedBullets((prev) => ({ ...prev, [`${expIdx}:0`]: "moved" }));
    } else if (s.kind === "bullet" && s.exp_index !== undefined && s.bullet_index !== undefined) {
      const expIdx = s.exp_index;
      const bIdx = s.bullet_index;
      setExperienceEntries((prev) =>
        prev.map((entry, ei) =>
          ei === expIdx
            ? {
                ...entry,
                bullets: entry.bullets.map((old, bi) =>
                  bi === bIdx ? s.suggested_text : old
                ),
              }
            : entry
        )
      );
      setHighlightedBullets((prev) => ({ ...prev, [`${expIdx}:${bIdx}`]: "updated" }));
    } else if (s.kind === "skill" && s.skill) {
      const skillToAdd = s.skill;
      setSkillGroups((prev) => {
        if (prev.length === 0) {
          return [{ category: "Skills", items: [skillToAdd] }];
        }
        return prev.map((g, i) => {
          if (i !== 0) return g;
          if (g.items.some((it) => it.toLowerCase() === skillToAdd.toLowerCase())) {
            return g;
          }
          return { ...g, items: [skillToAdd, ...g.items] };
        });
      });
    }
    setAppliedFixes((prev) => ({ ...prev, [s.id]: true }));
    pushToast({
      type: "success",
      title: "Fix Applied on Sheet",
      description: "Highlighted in green on preview. Click 'Save & Re-Score' to update the PDF.",
    });
  }

  function handleRevertSuggestion(s: TailorSuggestion) {
    const snap = appliedSnapshots[s.id];
    const fallback = initialSnapshot;
    if (s.kind === "summary") {
      setSummary(snap?.summary ?? (s.current_text || fallback?.summary || summary));
      setSummaryHighlighted(false);
    } else if (s.kind === "skills_reorder" || s.kind === "skill") {
      if (snap) {
        setSkillGroups(snap.skillGroups.map((g) => ({ category: g.category, items: [...g.items] })));
      } else if (s.kind === "skill" && s.skill) {
        const dropLow = s.skill.trim().toLowerCase();
        setSkillGroups((prev) =>
          prev
            .map((g) => ({ ...g, items: g.items.filter((it) => it.trim().toLowerCase() !== dropLow) }))
            .filter((g) => g.items.length > 0)
        );
      } else if (fallback) {
        setSkillGroups(fallback.skillGroups.map((g) => ({ category: g.category, items: [...g.items] })));
      }
      setSkillsHighlighted(false);
    } else if (s.kind === "project_reorder") {
      const src = snap?.projectEntries ?? fallback?.projectEntries;
      if (src) {
        setProjectEntries(src.map((p) => ({ ...p, bullets: [...p.bullets] })));
      }
      setHighlightedProjects({});
    } else if (s.kind === "reorder") {
      if (snap) {
        setExperienceEntries(snap.experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] })));
      } else if (s.exp_index !== undefined && s.bullet_index !== undefined) {
        // Move #1 bullet back to its original position after refresh
        const expIdx = s.exp_index;
        const origIdx = s.bullet_index;
        setExperienceEntries((prev) =>
          prev.map((entry, ei) => {
            if (ei !== expIdx || entry.bullets.length <= origIdx) return entry;
            const copy = [...entry.bullets];
            const [moved] = copy.splice(0, 1);
            copy.splice(origIdx, 0, moved);
            return { ...entry, bullets: copy };
          })
        );
      } else if (fallback) {
        setExperienceEntries(fallback.experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] })));
      }
      if (s.exp_index !== undefined) {
        setHighlightedBullets((prev) => {
          const next = { ...prev };
          delete next[`${s.exp_index}:0`];
          return next;
        });
      }
    } else if (s.kind === "bullet") {
      if (snap) {
        setExperienceEntries(snap.experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] })));
      } else if (s.exp_index !== undefined && s.bullet_index !== undefined && s.current_text) {
        const expIdx = s.exp_index;
        const bIdx = s.bullet_index;
        setExperienceEntries((prev) =>
          prev.map((entry, ei) =>
            ei === expIdx
              ? {
                  ...entry,
                  bullets: entry.bullets.map((cur, bi) => (bi === bIdx ? s.current_text : cur)),
                }
              : entry
          )
        );
      } else if (fallback) {
        setExperienceEntries(fallback.experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] })));
      }
      if (s.exp_index !== undefined) {
        setHighlightedBullets((prev) => {
          const next = { ...prev };
          delete next[`${s.exp_index}:${s.bullet_index ?? 0}`];
          return next;
        });
      }
    }

    if (snap) {
      setAppliedSnapshots((prev) => {
        const next = { ...prev };
        delete next[s.id];
        return next;
      });
    }
    setAppliedFixes((prev) => {
      const next = { ...prev };
      delete next[s.id];
      return next;
    });
    pushToast({
      type: "info",
      title: "Reverted Fix",
      description: `Restored original text for ${s.target_label}.`,
    });
  }

  function handleFixAll() {
    if (!data?.suggestions?.length) return;
    const pending = data.suggestions.filter((s) => !appliedFixes[s.id]);
    if (pending.length === 0) return;
    let nextSummary = summary;
    let nextSkills = skillGroups.map((g) => ({ category: g.category, items: [...g.items] }));
    let nextExps = experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] }));
    let nextProjs = projectEntries.map((p) => ({ ...p, bullets: [...p.bullets] }));
    const nextApplied: Record<string, boolean> = { ...appliedFixes };
    const nextBulletsHl: Record<string, "updated" | "moved"> = { ...highlightedBullets };
    const nextProjsHl: Record<string, boolean> = { ...highlightedProjects };

    // Apply content edits BEFORE reorders so bullet splices never shift indices under edits!
    const orderedPending = [...pending].sort((a, b) => {
      const aRe = a.kind === "reorder" || a.kind === "project_reorder" ? 1 : 0;
      const bRe = b.kind === "reorder" || b.kind === "project_reorder" ? 1 : 0;
      return aRe - bRe;
    });

    for (const s of orderedPending) {
      if (s.kind === "summary") {
        nextSummary = s.suggested_text;
        setSummaryHighlighted(true);
      } else if (s.kind === "skills_reorder" && s.suggested_skill_groups) {
        nextSkills = s.suggested_skill_groups.map((g) => ({ category: g.category, items: [...g.items] }));
        setSkillsHighlighted(true);
      } else if (s.kind === "reorder" && s.exp_index !== undefined && s.bullet_index !== undefined) {
        const ei = s.exp_index;
        const bi = s.bullet_index;
        if (nextExps[ei] && bi >= 0 && bi < nextExps[ei].bullets.length) {
          const [promoted] = nextExps[ei].bullets.splice(bi, 1);
          nextExps[ei].bullets.unshift(promoted);
          nextBulletsHl[`${ei}:0`] = "moved";
        }
      } else if (s.kind === "bullet" && s.exp_index !== undefined && s.bullet_index !== undefined) {
        const ei = s.exp_index;
        const bi = s.bullet_index;
        if (nextExps[ei] && bi >= 0 && bi < nextExps[ei].bullets.length) {
          nextExps[ei].bullets[bi] = s.suggested_text;
          nextBulletsHl[`${ei}:${bi}`] = "updated";
        }
      } else if (s.kind === "project_reorder" && s.project_index !== undefined) {
        const pi = s.project_index;
        if (pi >= 0 && pi < nextProjs.length) {
          const [promoted] = nextProjs.splice(pi, 1);
          nextProjs.unshift(promoted);
          nextProjsHl[promoted.name] = true;
        }
      }
      nextApplied[s.id] = true;
    }

    setSummary(nextSummary);
    setSkillGroups(nextSkills);
    setExperienceEntries(nextExps);
    setProjectEntries(nextProjs);
    setHighlightedBullets(nextBulletsHl);
    setHighlightedProjects(nextProjsHl);
    setAppliedFixes(nextApplied);
    pushToast({
      type: "success",
      title: `Applied ${pending.length} Fixes`,
      description: "Preview highlighted in green. Download PDF stays clean.",
    });
  }

  const [appliedRoadmap, setAppliedRoadmap] = useState<Record<string, boolean>>({});
  const [exactLiveScore, setExactLiveScore] = useState<number | null>(null);
  const [settingDefault, setSettingDefault] = useState(false);
  const [savedAsDefault, setSavedAsDefault] = useState(false);
  const [roadmapSnapshots, setRoadmapSnapshots] = useState<
    Record<
      string,
      {
        summary: string;
        skillGroups: SkillGroup[];
        experienceEntries: ExperienceEntry[];
        projectEntries: ProjectEntry[];
        addedBulletKey?: string;
      }
    >
  >({});

  function handleApplyRoadmapStep(step: NonNullable<TailorData["roadmap_to_95"]>[number]) {
    const stepId = step.id || step.title;
    const nextBulletKey =
      step.kind === "roadmap_bullet" && experienceEntries.length > 0
        ? `0:${experienceEntries[0].bullets.length}`
        : undefined;
    setRoadmapSnapshots((prev) => ({
      ...prev,
      [stepId]: {
        summary,
        skillGroups: skillGroups.map((g) => ({ category: g.category, items: [...g.items] })),
        experienceEntries: experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] })),
        projectEntries: projectEntries.map((p) => ({ ...p, bullets: [...p.bullets] })),
        addedBulletKey: nextBulletKey,
      },
    }));

    if (step.kind === "roadmap_skills" && step.skills_to_add?.length) {
      const toAdd = step.skills_to_add;
      setSkillGroups((prev) => insertSkillsIntoMatchingCategories(prev, toAdd));
      setSkillsHighlighted(true);
    } else if (step.kind === "roadmap_project" && step.draft_project) {
      const proj = { ...step.draft_project, bullets: [...step.draft_project.bullets] };
      setProjectEntries((prev) =>
        prev.some((p) => p.name.toLowerCase() === proj.name.toLowerCase()) ? prev : [proj, ...prev]
      );
      setHighlightedProjects((prev) => ({ ...prev, [proj.name]: true }));
    } else if (step.kind === "roadmap_summary" && step.draft_summary) {
      setSummary(step.draft_summary);
      setSummaryHighlighted(true);
    } else if (step.kind === "roadmap_bullet" && step.draft_bullet) {
      const bullet = step.draft_bullet;
      setExperienceEntries((prev) => {
        if (prev.length === 0) return prev;
        if (prev[0].bullets.some((b) => b.trim().toLowerCase() === bullet.trim().toLowerCase())) {
          return prev;
        }
        const nextIdx = prev[0].bullets.length;
        setHighlightedBullets((hb) => ({ ...hb, [`0:${nextIdx}`]: "updated" }));
        return prev.map((entry, i) =>
          i === 0 ? { ...entry, bullets: [...entry.bullets, bullet] } : entry
        );
      });
    }

    setAppliedRoadmap((prev) => ({ ...prev, [stepId]: true }));
    pushToast({
      type: "success",
      title: "Draft Added on Sheet",
      description: "Highlighted in green. Edit placeholders with your real details before downloading.",
    });
  }

  function handleRevertRoadmapStep(step: NonNullable<TailorData["roadmap_to_95"]>[number]) {
    const stepId = step.id || step.title;
    const snap = roadmapSnapshots[stepId];
    if (snap) {
      setSummary(snap.summary);
      setSkillGroups(snap.skillGroups.map((g) => ({ category: g.category, items: [...g.items] })));
      setExperienceEntries(snap.experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] })));
      setProjectEntries(snap.projectEntries.map((p) => ({ ...p, bullets: [...p.bullets] })));
      if (snap.addedBulletKey) {
        setHighlightedBullets((prev) => {
          const next = { ...prev };
          delete next[snap.addedBulletKey!];
          return next;
        });
      }
      setRoadmapSnapshots((prev) => {
        const next = { ...prev };
        delete next[stepId];
        return next;
      });
    } else {
      // Post-refresh revert without in-memory snapshot: surgically remove the exact item added by this card
      if (step.kind === "roadmap_summary") {
        const draft = (step.draft_summary || "").trim();
        const tail = draft ? draft.split(". ").slice(-1)[0].trim().replace(/\.$/, "") : "";
        setSummary((prev) => {
          const cur = prev.trim();
          if (tail && cur.toLowerCase().includes(tail.toLowerCase())) {
            const idx = cur.toLowerCase().indexOf(tail.toLowerCase());
            const stripped = `${cur.slice(0, idx)} ${cur.slice(idx + tail.length)}`.replace(/\s+/g, " ").replace(/\s+\./g, ".").replace(/\.{2,}$/, ".").trim();
            return stripped;
          }
          if (draft && cur.toLowerCase() === draft.toLowerCase()) {
            return initialSnapshot?.summary || "";
          }
          return cur;
        });
        setSummaryHighlighted(false);
      } else if (step.kind === "roadmap_skills" && step.skills_to_add?.length) {
        const dropSet = new Set(step.skills_to_add.map((x) => x.toLowerCase()));
        setSkillGroups((prev) =>
          prev
            .map((g) => ({ ...g, items: g.items.filter((it) => !dropSet.has(it.toLowerCase())) }))
            .filter((g) => g.items.length > 0)
        );
      } else if (step.kind === "roadmap_project" && step.draft_project) {
        const dropName = step.draft_project.name.trim().toLowerCase();
        setProjectEntries((prev) => prev.filter((p) => p.name.trim().toLowerCase() !== dropName));
      } else if (step.kind === "roadmap_bullet" && step.draft_bullet) {
        const dropB = step.draft_bullet.trim().toLowerCase();
        setExperienceEntries((prev) =>
          prev.map((e, ei) => {
            const kept: string[] = [];
            e.bullets.forEach((b, bi) => {
              if (b.trim().toLowerCase() === dropB) {
                setHighlightedBullets((hb) => {
                  const n = { ...hb };
                  delete n[`${ei}:${bi}`];
                  return n;
                });
              } else {
                kept.push(b);
              }
            });
            return { ...e, bullets: kept };
          })
        );
      }
    }
    setAppliedRoadmap((prev) => {
      const next = { ...prev };
      delete next[stepId];
      return next;
    });
    if (step.kind === "roadmap_summary") setSummaryHighlighted(false);
    if (step.kind === "roadmap_skills") setSkillsHighlighted(false);
    if (step.kind === "roadmap_project") setHighlightedProjects({});
    if (step.kind === "roadmap_bullet") {
      setHighlightedBullets((prev) => {
        const next = { ...prev };
        Object.keys(next).forEach((k) => {
          if (k.startsWith("0:") && next[k] === "updated") delete next[k];
        });
        return next;
      });
    }
    pushToast({
      type: "info",
      title: "Reverted Box",
      description: `Removed changes from ${step.section}. Click Save & Re-Score to persist.`,
    });
  }

  async function handleSetAsDefaultResume() {
    if (!data) return;
    setSettingDefault(true);
    try {
      const res = await authFetch(`/api/v1/jobs/${jobId}/tailor-resume/set-default`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          summary,
          skills: skillGroups.flatMap((g) => g.items),
          skill_groups: skillGroups,
          experience: experienceEntries,
          experience_bullets: experienceEntries.flatMap((e) => e.bullets),
          projects: projectEntries,
          education: educationEntries,
          certifications: certificationEntries,
          custom_sections: customSections,
          template_id: templateId,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || "Failed");
      }
      setSavedAsDefault(true);
      pushToast({
        type: "success",
        title: "Default Profile Resume Updated",
        description: "This clean tailored PDF is now your default profile resume.",
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Could not update default profile resume",
        description: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setSettingDefault(false);
    }
  }

  function handleFixAllRoadmap() {
    if (!data?.roadmap_to_95?.length) return;
    const pending = data.roadmap_to_95.filter(
      (st) => st.kind && st.kind !== "roadmap_info" && !appliedRoadmap[st.id || st.title]
    );
    if (pending.length === 0) return;

    let nextSum = summary;
    let nextSkills = skillGroups.map((g) => ({ category: g.category, items: [...g.items] }));
    let nextExps = experienceEntries.map((e) => ({ ...e, bullets: [...e.bullets] }));
    let nextProjs = projectEntries.map((p) => ({ ...p, bullets: [...p.bullets] }));
    const nextApplied: Record<string, boolean> = { ...appliedRoadmap };
    const nextBulletsHl: Record<string, "updated" | "moved"> = { ...highlightedBullets };
    const nextProjsHl: Record<string, boolean> = { ...highlightedProjects };

    for (const step of pending) {
      const stepId = step.id || step.title;
      if (step.kind === "roadmap_skills" && step.skills_to_add?.length) {
        nextSkills = insertSkillsIntoMatchingCategories(nextSkills, step.skills_to_add);
        setSkillsHighlighted(true);
      } else if (step.kind === "roadmap_project" && step.draft_project) {
        const proj = { ...step.draft_project, bullets: [...step.draft_project.bullets] };
        if (!nextProjs.some((p) => p.name.toLowerCase() === proj.name.toLowerCase())) {
          nextProjs = [proj, ...nextProjs];
        }
        nextProjsHl[proj.name] = true;
      } else if (step.kind === "roadmap_summary" && step.draft_summary) {
        nextSum = step.draft_summary;
        setSummaryHighlighted(true);
      } else if (step.kind === "roadmap_bullet" && step.draft_bullet && nextExps.length > 0) {
        if (
          !nextExps[0].bullets.some(
            (b) => b.trim().toLowerCase() === step.draft_bullet!.trim().toLowerCase()
          )
        ) {
          const idx = nextExps[0].bullets.length;
          nextExps[0] = { ...nextExps[0], bullets: [...nextExps[0].bullets, step.draft_bullet] };
          nextBulletsHl[`0:${idx}`] = "updated";
        }
      }
      nextApplied[stepId] = true;
    }

    setSummary(nextSum);
    setSkillGroups(nextSkills);
    setExperienceEntries(nextExps);
    setProjectEntries(nextProjs);
    setHighlightedBullets(nextBulletsHl);
    setHighlightedProjects(nextProjsHl);
    setAppliedRoadmap(nextApplied);
    pushToast({
      type: "success",
      title: `Added ${pending.length} Editable Drafts`,
      description: "Preview highlighted in green. Edit placeholders with your real details, then Save & Re-Score.",
    });
  }

  async function handleResetAll() {
    if (!data) return;
    setSaving(true);
    try {
      const res = await authFetch(`/api/v1/jobs/${jobId}/tailor-resume/reset`, {
        method: "POST",
      });
      if (!res.ok) throw new Error("Reset failed");
      setAppliedFixes({});
      setAppliedSnapshots({});
      setAppliedRoadmap({});
      setRoadmapSnapshots({});
      setInitialSnapshot(null);
      setSummaryHighlighted(false);
      setSkillsHighlighted(false);
      setHighlightedBullets({});
      setHighlightedProjects({});
      await loadTailored();
      pushToast({
        type: "info",
        title: "Reverted to Original Master Resume",
        description: "All saved tailored changes cleared. All Fix This cards are available again.",
      });
    } catch {
      pushToast({ type: "error", title: "Could not revert to master resume" });
    } finally {
      setSaving(false);
    }
  }

  function handleBackClick() {
    const params = new URLSearchParams(window.location.search);
    const returnTo = params.get("returnTo");
    if (returnTo && returnTo.startsWith("/")) {
      window.history.pushState({}, "", returnTo);
      window.dispatchEvent(new PopStateEvent("popstate"));
      return;
    }
    onBack();
  }

  async function handleAttach() {
    if (!data) return;
    setSaving(true);
    let savedId = data.id;
    let savedCompany = data.company_name;
    let savedExtId = data.external_job_id;
    try {
      const flatSkills = skillGroups.flatMap((g) => g.items);
      const res = await authFetch(`/api/v1/jobs/${jobId}/tailor-resume`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          summary,
          skills: flatSkills,
          skill_groups: skillGroups,
          experience: experienceEntries,
          experience_bullets: experienceEntries.flatMap((e) => e.bullets),
          projects: projectEntries,
          education: educationEntries,
          certifications: certificationEntries,
          custom_sections: customSections,
          template_id: templateId,
        }),
      });
      if (res.ok) {
        const updated: TailorData = await res.json();
        savedId = updated.id;
        savedCompany = updated.company_name || savedCompany;
        savedExtId = updated.external_job_id || savedExtId;
        hydrateFromData(updated);
      }
    } catch {
      // Proceed with existing saved id if offline blip
    } finally {
      setSaving(false);
    }

    pushToast({
      type: "success",
      title: "Updated Resume Attached",
      description: "Opening Request Referral with your latest tailored resume.",
    });

    const params = new URLSearchParams(window.location.search);
    const returnTo = params.get("returnTo");
    if (returnTo && returnTo.startsWith("/")) {
      const [basePath, rawQuery = ""] = returnTo.split("?");
      const retParams = new URLSearchParams(rawQuery);
      retParams.set("job_resume_id", savedId);
      const next = `${basePath}?${retParams.toString()}`;
      window.history.pushState({}, "", next);
      window.dispatchEvent(new PopStateEvent("popstate"));
      return;
    }
    onAttachToCheckout(jobId, savedId, savedCompany, savedExtId);
  }

  const contact = data?.tailored_sections.contact || {
    full_name: data?.tailored_sections.full_name,
    email: data?.tailored_sections.email,
    phone: data?.tailored_sections.phone,
    location: data?.tailored_sections.location,
    linkedin_url: data?.tailored_sections.linkedin_url,
  };

  const isNewText = (raw: string) => {
    if (!showHighlights || !masterNorm) return false;
    const norm = raw.toLowerCase().replace(/\s+/g, " ").trim();
    if (norm.length < 2) return false;
    return !masterNorm.includes(norm);
  };

  // Real-time EXACT score via stateless backend /score-preview (zero drift between Live and saved/refreshed score!)
  useEffect(() => {
    if (!data) return;
    const timer = window.setTimeout(async () => {
      try {
        const res = await authFetch(`/api/v1/jobs/${jobId}/score-preview`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            summary,
            skills: skillGroups.flatMap((g) => g.items),
            skill_groups: skillGroups,
            experience: experienceEntries,
            experience_bullets: experienceEntries.flatMap((e) => e.bullets),
            projects: projectEntries,
            education: educationEntries,
            certifications: certificationEntries,
            custom_sections: customSections,
          }),
        });
        if (res.ok) {
          const d = await res.json();
          if (typeof d.overall_score === "number") {
            setExactLiveScore(d.overall_score);
          }
        }
      } catch {
        // Keep last known score on transient blip
      }
    }, 180);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [summary, skillGroups, experienceEntries, projectEntries, educationEntries, certificationEntries, customSections]);

  const totalAvailableLift = (data?.suggestions || []).reduce(
    (acc, s) => acc + (!appliedFixes[s.id] ? s.estimated_points ?? 2 : 0),
    0
  );
  const liveScore = exactLiveScore ?? data?.tailored_score ?? 0;
  const remainingHeadroom = Math.max(0, 100 - liveScore);
  const cappedAvailableLift = Math.min(totalAvailableLift, remainingHeadroom);
  const hasUnappliedSuggestions = (data?.suggestions || []).some(
    (s) => !appliedFixes[s.id]
  );

  const paperFontClass =
    templateId === "classic" || templateId === "market" ? "font-serif" : "font-sans";
  const paperAccentText =
    templateId === "modern"
      ? "text-blue-900"
      : templateId === "market"
        ? "text-black"
        : "text-slate-950";
  const paperRuleClass =
    templateId === "modern"
      ? "border-blue-900 border-b-2"
      : templateId === "market"
        ? "border-slate-950 border-b"
        : "border-slate-900 border-b";
  const paperDensity =
    templateId === "market"
      ? "text-[11.5px] leading-snug p-7"
      : "text-[12.5px] leading-relaxed p-10";

  return (
    <div className="mx-auto max-w-7xl space-y-4 px-4 py-5 sm:px-6 lg:px-8">
      {/* Top Toolbar */}
      <Card padding="md" className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={handleBackClick}
            className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-600 hover:text-slate-900"
          >
            <ArrowLeft className="h-4 w-4" />
            Back
          </button>
        </div>

        {data && (
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex flex-wrap items-center gap-1 rounded-xl border border-slate-200 bg-slate-50 p-1">
              {TEMPLATES.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => handleSelectTemplate(t.id)}
                  className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                    templateId === t.id
                      ? "bg-indigo-600 text-white shadow-xs"
                      : "text-slate-600 hover:bg-white hover:text-slate-900"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={handleResetAll}
              disabled={!initialSnapshot}
              title="Revert all edits back to original"
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Revert All
            </button>

            <button
              type="button"
              onClick={handleSaveEdits}
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-60"
            >
              {saving ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
              )}
              Save &amp; Re-Score
            </button>

            <button
              type="button"
              onClick={handleSetAsDefaultResume}
              disabled={settingDefault}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition disabled:opacity-60 ${
                savedAsDefault
                  ? "border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                  : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50"
              }`}
            >
              {settingDefault ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : savedAsDefault ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              ) : (
                <Sparkles className="h-3.5 w-3.5 text-slate-500" />
              )}
              {savedAsDefault ? "Saved as Default" : "Set as Default Resume"}
            </button>

            <button
              type="button"
              onClick={handleDownloadPdf}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5" />
              Download PDF
            </button>

            <button
              type="button"
              onClick={handleAttach}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              <Send className="h-3.5 w-3.5" />
              Attach to Referral Request
            </button>
          </div>
        )}
      </Card>

      {loading ? (
        <Card padding="lg" className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
          Preparing your live editable resume...
        </Card>
      ) : !data ? (
        <Card padding="lg" className="space-y-3 py-12 text-center">
          <Sparkles className="mx-auto h-8 w-8 text-indigo-600" />
          <h2 className="font-heading text-lg font-bold text-slate-900">
            ReferHub Pro Required
          </h2>
          {teaser && (
            <p className="text-sm text-slate-600">
              Shortlist Score: <strong>{teaser.score}%</strong> · {teaser.count} missing keywords
            </p>
          )}
          <button
            type="button"
            onClick={() => setProModalOpen(true)}
            className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            Upgrade to Pro — ₹49/mo
          </button>
        </Card>
      ) : viewMode === "interview" ? (
        loadingPrep ? (
          <Card padding="lg" className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
            Generating role-grounded interview prep...
          </Card>
        ) : prep ? (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card padding="lg" className="space-y-3">
              <h3 className="font-heading text-sm font-extrabold text-slate-950">
                5 Likely Technical Questions
              </h3>
              <ol className="space-y-2.5 text-xs text-slate-700">
                {prep.questions.map((q, idx) => (
                  <li key={idx} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <div className="font-semibold text-slate-900">
                      {idx + 1}. {q.question}
                    </div>
                    <div className="mt-1 text-[11px] font-medium text-indigo-600">
                      Focus: {q.focus}
                    </div>
                  </li>
                ))}
              </ol>
            </Card>

            <div className="space-y-4">
              <Card padding="lg" className="space-y-2">
                <h3 className="font-heading text-sm font-extrabold text-slate-950">
                  60-Second Self-Intro Script
                </h3>
                <p className="text-xs leading-relaxed text-slate-700">
                  {prep.self_intro_60s}
                </p>
              </Card>
              <Card padding="lg" className="space-y-2">
                <h3 className="font-heading text-sm font-extrabold text-slate-950">
                  2-Minute Project Deep-Dive Script
                </h3>
                <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-700">
                  {prep.project_deep_dive_2m}
                </pre>
              </Card>
              <Card padding="lg" className="space-y-2">
                <h3 className="font-heading text-sm font-extrabold text-slate-950">
                  Notice Period &amp; Expected CTC (India)
                </h3>
                <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-700">
                  {prep.ctc_notice_script}
                </pre>
              </Card>
            </div>
          </div>
        ) : null
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Left: Compact Fit & Gaps Summary */}
          <Card padding="md" className="space-y-4 lg:col-span-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="font-heading text-sm font-extrabold text-slate-950">
                  {data.job_title}
                </h2>
                <p className="text-xs text-slate-500">{data.company_name}</p>
              </div>
              <div className="flex flex-col items-end gap-1">
                <Badge variant="amber" className="font-mono text-[11px]">
                  Base: {data.base_score}%
                </Badge>
                <Badge variant="emerald" className="font-mono text-[11px] font-bold">
                  Live: {liveScore}%
                </Badge>
              </div>
            </div>

            <div className="space-y-1.5 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3 text-xs text-emerald-950">
              <div className="font-bold">Why You&apos;ll Pass</div>
              {data.why_you_pass.map((b) => (
                <div key={b} className="flex items-start gap-1.5">
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                  <span>{b}</span>
                </div>
              ))}
            </div>

            <div className="space-y-1.5 rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-950">
              <div className="font-bold">Watch Out For</div>
              {data.watch_out_for.map((b) => (
                <div key={b} className="flex items-start gap-1.5">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <span>{b}</span>
                </div>
              ))}
            </div>

            {data.missing_keywords.length > 0 && (
              <div>
                <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Missing Keywords (Not Injected)
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {data.missing_keywords.map((kw) => (
                    <Badge key={kw} variant="rose">
                      {kw}
                    </Badge>
                  ))}
                </div>
              </div>
            )}

            {data.suggestions && data.suggestions.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                    Suggested Fixes ({data.suggestions.length})
                  </div>
                  {hasUnappliedSuggestions && (
                    <button
                      type="button"
                      onClick={handleFixAll}
                      className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-emerald-700"
                    >
                      {cappedAvailableLift > 0
                        ? `Fix All (+${cappedAvailableLift}% ATS)`
                        : "Apply All"}
                    </button>
                  )}
                </div>
                {liveScore >= 100 && hasUnappliedSuggestions && (
                  <p className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-2.5 py-1.5 text-[11px] font-medium text-emerald-900">
                    Already at 100% ATS — modify these to improve readability and get your resume shortlisted.
                  </p>
                )}
                {data.suggestions.map((s) => {
                  const applied = Boolean(appliedFixes[s.id]);
                  const pts = Math.min(s.estimated_points ?? 0, remainingHeadroom);
                  return (
                    <div
                      key={s.id}
                      className={`space-y-1.5 rounded-xl border p-3 text-xs transition ${
                        applied
                          ? "border-emerald-300 bg-emerald-50/50"
                          : "border-slate-200 bg-slate-50/80"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-bold text-slate-900">
                            {s.target_label}
                          </span>
                          <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-800">
                            {pts > 0 ? `+${pts}% ATS` : "Shortlist Polish"}
                          </span>
                        </div>
                        {applied ? (
                          <div className="flex items-center gap-1.5">
                            <span className="rounded-lg bg-emerald-100 px-2 py-1 text-[11px] font-semibold text-emerald-800">
                              Applied ✓
                            </span>
                            <button
                              type="button"
                              onClick={() => handleRevertSuggestion(s)}
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2 py-1 text-[11px] font-semibold text-slate-700 transition hover:bg-slate-100"
                            >
                              <RotateCcw className="h-3 w-3" />
                              Revert
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleApplySuggestion(s)}
                            className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-emerald-700"
                          >
                            Fix This
                          </button>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-500">{s.reason}</p>
                      <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[11px] text-emerald-950">
                        {s.suggested_text}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {data.roadmap_to_95 && data.roadmap_to_95.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-indigo-700">
                    Path to 98+ ATS Score (Editable Drafts)
                  </div>
                  {data.roadmap_to_95.some(
                    (st) => st.kind && st.kind !== "roadmap_info" && !appliedRoadmap[st.id || st.title]
                  ) && (
                    <button
                      type="button"
                      onClick={handleFixAllRoadmap}
                      className="rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-indigo-700"
                    >
                      Fix All
                    </button>
                  )}
                </div>
                {data.roadmap_to_95.map((step, i) => {
                  const stepId = step.id || step.title;
                  const applied = Boolean(appliedRoadmap[stepId]);
                  const actionable = step.kind && step.kind !== "roadmap_info";
                  return (
                  <div
                    key={stepId || i}
                    className={`space-y-1.5 rounded-xl border p-3 text-xs transition ${
                      applied
                        ? "border-emerald-300 bg-emerald-50/60"
                        : "border-indigo-200 bg-indigo-50/60"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-bold text-slate-900">{step.section}</span>
                        <span className="rounded bg-indigo-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-indigo-800">
                          {liveScore >= 100 ? "Shortlist Polish" : step.impact}
                        </span>
                      </div>
                      {actionable && (
                        applied ? (
                          <div className="flex items-center gap-1.5">
                            <span className="rounded-lg bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
                              Added ✓
                            </span>
                            <button
                              type="button"
                              onClick={() => handleRevertRoadmapStep(step)}
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100"
                            >
                              <RotateCcw className="h-3 w-3" />
                              Revert
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleApplyRoadmapStep(step)}
                            className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-emerald-700"
                          >
                            Fix This
                          </button>
                        )
                      )}
                    </div>
                    <div className="font-semibold text-indigo-950">{step.title}</div>
                    <p className="text-[11px] leading-relaxed text-slate-600">{step.detail}</p>
                    {step.draft_bullet && (
                      <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[11px] text-emerald-950">
                        {step.draft_bullet}
                      </div>
                    )}
                    {step.draft_project && (
                      <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[11px] text-emerald-950">
                        <div className="font-bold">{step.draft_project.name}</div>
                        <ul className="mt-0.5 list-disc pl-4">
                          {step.draft_project.bullets.map((b, bi) => (
                            <li key={bi}>{b}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                  );
                })}
              </div>
            )}

            <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-3 text-xs">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-700">
                + Add Section Manually
              </div>
              <select
                value={newSecType}
                onChange={(e) =>
                  setNewSecType(
                    e.target.value as "projects" | "education" | "certifications" | "experience" | "other"
                  )
                }
                className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
              >
                <option value="education">Education</option>
                <option value="projects">Projects</option>
                <option value="certifications">Certifications</option>
                <option value="experience">Work Experience</option>
                <option value="other">Other (Custom Section Name)</option>
              </select>

              {newSecType === "other" && (
                <input
                  type="text"
                  value={newSecCustomTitle}
                  onChange={(e) => setNewSecCustomTitle(e.target.value)}
                  placeholder="Section name (e.g. Achievements, Awards, Open Source)"
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                />
              )}

              {newSecType === "education" && (
                <>
                  <input
                    type="text"
                    value={newSecField1}
                    onChange={(e) => setNewSecField1(e.target.value)}
                    placeholder="Institution / College name"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={newSecField2}
                    onChange={(e) => setNewSecField2(e.target.value)}
                    placeholder="Degree & Grade (e.g. B.Tech CSE - 8.2 CGPA)"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={newSecField3}
                    onChange={(e) => setNewSecField3(e.target.value)}
                    placeholder="Dates (e.g. 2019 – 2023)"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                </>
              )}

              {newSecType === "projects" && (
                <>
                  <input
                    type="text"
                    value={newSecField1}
                    onChange={(e) => setNewSecField1(e.target.value)}
                    placeholder="Project title"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={newSecField2}
                    onChange={(e) => setNewSecField2(e.target.value)}
                    placeholder="Tech stack (e.g. Python, FastAPI, AWS)"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <textarea
                    rows={2}
                    value={newSecBullets}
                    onChange={(e) => setNewSecBullets(e.target.value)}
                    placeholder="Bullets (one per line)"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                </>
              )}

              {newSecType === "certifications" && (
                <>
                  <input
                    type="text"
                    value={newSecField1}
                    onChange={(e) => setNewSecField1(e.target.value)}
                    placeholder="Certification name"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={newSecField2}
                    onChange={(e) => setNewSecField2(e.target.value)}
                    placeholder="Issuer / details (optional)"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                </>
              )}

              {newSecType === "experience" && (
                <>
                  <input
                    type="text"
                    value={newSecField1}
                    onChange={(e) => setNewSecField1(e.target.value)}
                    placeholder="Job Title"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={newSecField2}
                    onChange={(e) => setNewSecField2(e.target.value)}
                    placeholder="Company Name"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={newSecField3}
                    onChange={(e) => setNewSecField3(e.target.value)}
                    placeholder="Dates | Location (e.g. 2024 – Present | Hyderabad)"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <textarea
                    rows={2}
                    value={newSecBullets}
                    onChange={(e) => setNewSecBullets(e.target.value)}
                    placeholder="Bullets (one per line)"
                    className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                </>
              )}

              {newSecType === "other" && (
                <textarea
                  rows={2}
                  value={newSecBullets}
                  onChange={(e) => setNewSecBullets(e.target.value)}
                  placeholder="Items / bullet points (one per line)"
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                />
              )}

              <button
                type="button"
                onClick={() => {
                  const bullets = newSecBullets
                    .split("\n")
                    .map((b) => b.trim())
                    .filter(Boolean);
                  if (newSecType === "education" && newSecField1.trim()) {
                    setEducationEntries((prev) => [
                      ...prev,
                      {
                        institution: newSecField1.trim(),
                        degree: newSecField2.trim(),
                        dates: newSecField3.trim(),
                      },
                    ]);
                  } else if (newSecType === "projects" && newSecField1.trim()) {
                    setProjectEntries((prev) => [
                      ...prev,
                      {
                        name: newSecField1.trim(),
                        tech_stack: newSecField2.trim(),
                        bullets: bullets.length ? bullets : ["Describe what you built and the measurable impact."],
                      },
                    ]);
                  } else if (newSecType === "certifications" && newSecField1.trim()) {
                    setCertificationEntries((prev) => [
                      ...prev,
                      { name: newSecField1.trim(), details: newSecField2.trim() },
                    ]);
                  } else if (newSecType === "experience" && newSecField1.trim()) {
                    const [datesPart, locPart] = newSecField3.split("|").map((x) => x.trim());
                    setExperienceEntries((prev) => [
                      ...prev,
                      {
                        title: newSecField1.trim(),
                        company: newSecField2.trim(),
                        dates: datesPart || "",
                        location: locPart || "",
                        bullets: bullets.length ? bullets : ["Add your key achievement bullet here."],
                      },
                    ]);
                  } else if (newSecType === "other" && newSecCustomTitle.trim() && bullets.length) {
                    setCustomSections((prev) => [
                      ...prev,
                      { title: newSecCustomTitle.trim(), items: bullets },
                    ]);
                  } else {
                    pushToast({ type: "error", title: "Fill in the required section fields first" });
                    return;
                  }
                  setNewSecField1("");
                  setNewSecField2("");
                  setNewSecField3("");
                  setNewSecBullets("");
                  setNewSecCustomTitle("");
                  pushToast({
                    type: "success",
                    title: "Section Added",
                    description: "Added live to the A4 sheet. Click 'Save & Re-Score' to persist it.",
                  });
                }}
                className="w-full rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800"
              >
                + Add to Resume
              </button>
            </div>

            <p className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-600">
              <strong>Tip:</strong> Click any summary, skill line, or bullet directly on the A4 sheet to edit inline. Green highlights are <strong>preview-only</strong> and never included when you download or send to a referrer.
            </p>
          </Card>

          {/* Right: Live Editable A4 Paper Canvas OR Embedded PDF Preview */}
          <div className="lg:col-span-8">
            {viewMode === "canvas" ? (
              <div className="rounded-2xl border border-slate-300 bg-slate-200/70 p-4 sm:p-6">
                <div className="mx-auto mb-3 flex max-w-[794px] flex-wrap items-center justify-between gap-2 text-[11px]">
                  <span className="inline-flex items-center gap-1.5 text-slate-700">
                    <span className="inline-block h-2.5 w-2.5 rounded-xs border border-emerald-500 bg-emerald-100" />
                    Green highlight = newly added/edited vs. master resume (clean on Download &amp; Refer)
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowHighlights((v) => !v)}
                    className={`rounded-lg border px-2 py-0.5 font-semibold transition ${
                      showHighlights
                        ? "border-emerald-400 bg-emerald-50 text-emerald-800"
                        : "border-slate-300 bg-white text-slate-600"
                    }`}
                  >
                    Highlights: {showHighlights ? "On" : "Off"}
                  </button>
                </div>
                <div
                  className={`mx-auto max-w-[794px] rounded-md bg-white text-slate-900 shadow-lg ring-1 ring-slate-200 ${paperFontClass} ${paperDensity}`}
                >
                  {/* 1. Header */}
                  <div className={`pb-2.5 ${paperRuleClass}`}>
                    <h1
                      className={`text-2xl font-bold tracking-tight ${paperAccentText}`}
                    >
                      {contact.full_name}
                    </h1>
                    <p className="mt-0.5 text-[11px] text-slate-600">
                      {[contact.email, contact.phone, contact.location, contact.linkedin_url]
                        .filter(Boolean)
                        .join(" | ")}
                    </p>
                  </div>

                  {/* 2. PROFESSIONAL SUMMARY (Editable inline) */}
                  <section className="mt-4">
                    <h2 className={`mb-1.5 text-[11px] font-bold uppercase tracking-wider ${paperAccentText} ${templateId === "modern" ? "border-b border-slate-200 pb-0.5" : ""}`}>
                      Professional Summary
                    </h2>
                    <div
                      contentEditable
                      suppressContentEditableWarning
                      onBlur={(e) => setSummary(e.currentTarget.textContent || "")}
                      className={`rounded px-2 py-1 outline-none ring-indigo-300 focus:ring-2 ${
                        showHighlights && (summaryHighlighted || isNewText(summary))
                          ? "border-l-2 border-emerald-500 bg-emerald-50 text-emerald-950"
                          : "hover:bg-slate-50"
                      }`}
                    >
                      {summary}
                    </div>
                  </section>

                  {/* 3. TECHNICAL SKILLS (Editable inline per category) */}
                  {skillGroups.length > 0 && (
                    <section className="mt-4">
                      <h2 className={`mb-1.5 text-[11px] font-bold uppercase tracking-wider ${paperAccentText} ${templateId === "modern" ? "border-b border-slate-200 pb-0.5" : ""}`}>
                        Technical Skills
                      </h2>
                      <div
                        className={`space-y-1 rounded px-1.5 py-1 ${
                          showHighlights && skillsHighlighted
                            ? "border-l-2 border-emerald-500 bg-emerald-50/70"
                            : ""
                        }`}
                      >
                        {skillGroups.map((g, gIdx) => (
                          <div key={`${g.category}-${gIdx}`} className="flex flex-wrap gap-x-1">
                            <span className="font-bold">{g.category}:</span>
                            <span
                              contentEditable
                              suppressContentEditableWarning
                              onBlur={(e) => {
                                const text = e.currentTarget.textContent || "";
                                const nextItems = text
                                  .split(",")
                                  .map((s) => s.trim())
                                  .filter(Boolean);
                                setSkillGroups((prev) =>
                                  prev.map((item, i) =>
                                    i === gIdx ? { ...item, items: nextItems } : item
                                  )
                                );
                              }}
                              className="rounded px-1 outline-none ring-indigo-300 hover:bg-slate-50 focus:ring-2"
                            >
                              {g.items.map((it, ii) => (
                                <span
                                  key={`${it}-${ii}`}
                                  className={
                                    isNewText(it)
                                      ? "rounded bg-emerald-50 px-1 text-emerald-900 ring-1 ring-emerald-200"
                                      : ""
                                  }
                                >
                                  {it}
                                  {ii < g.items.length - 1 ? ", " : ""}
                                </span>
                              ))}
                            </span>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* 4. WORK EXPERIENCE (Editable inline bullets, locked headers) */}
                  {experienceEntries.length > 0 && (
                    <section className="mt-4">
                      <h2 className={`mb-1.5 text-[11px] font-bold uppercase tracking-wider ${paperAccentText} ${templateId === "modern" ? "border-b border-slate-200 pb-0.5" : ""}`}>
                        Work Experience
                      </h2>
                      <div className="space-y-3">
                        {experienceEntries.map((exp, eIdx) => (
                          <div key={`${exp.company}-${exp.title}-${eIdx}`}>
                            <div className="flex flex-wrap items-baseline justify-between gap-2">
                              <div>
                                <span className="font-bold">{exp.title}</span>
                                {exp.company && <span> &ndash; {exp.company}</span>}
                              </div>
                              <span className="text-[11px] text-slate-600">
                                {[exp.dates, exp.location].filter(Boolean).join(" | ")}
                              </span>
                            </div>
                            <ul className="mt-1 list-disc space-y-1 pl-5">
                              {exp.bullets.map((b, bIdx) => {
                                const bTag = highlightedBullets[`${eIdx}:${bIdx}`];
                                const isHl = showHighlights && (Boolean(bTag) || isNewText(b));
                                return (
                                <li
                                  key={bIdx}
                                  contentEditable
                                  suppressContentEditableWarning
                                  onBlur={(e) => {
                                    const nextText = (e.currentTarget.textContent || "")
                                      .replace(/^(?:Moved to #1|Updated)\s*/gi, "")
                                      .trim();
                                    setExperienceEntries((prev) =>
                                      prev.map((entry, i) =>
                                        i === eIdx
                                          ? {
                                              ...entry,
                                              bullets: entry.bullets.map((old, j) =>
                                                j === bIdx ? nextText : old
                                              ),
                                            }
                                          : entry
                                      )
                                    );
                                  }}
                                  className={`rounded px-1.5 py-0.5 outline-none ring-indigo-300 focus:ring-2 ${
                                    isHl
                                      ? "border-l-2 border-emerald-500 bg-emerald-50 text-emerald-950"
                                      : "hover:bg-slate-50"
                                  }`}
                                >
                                  {b}
                                </li>
                                );
                              })}
                            </ul>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* 5. PROJECTS */}
                  {projectEntries.length > 0 && (
                    <section className="mt-4">
                      <h2 className={`mb-1.5 text-[11px] font-bold uppercase tracking-wider ${paperAccentText} ${templateId === "modern" ? "border-b border-slate-200 pb-0.5" : ""}`}>
                        Projects
                      </h2>
                      <div className="space-y-2">
                        {projectEntries.map((p, idx) => {
                          const pHl = showHighlights && Boolean(highlightedProjects[p.name]);
                          return (
                          <div
                            key={`${p.name}-${idx}`}
                            className={`rounded px-1.5 py-0.5 ${
                              pHl ? "border-l-2 border-emerald-500 bg-emerald-50/80" : ""
                            }`}
                          >
                            <div className="font-bold">
                              {p.name}
                              {p.tech_stack ? ` (${p.tech_stack})` : ""}
                            </div>
                            <ul className="mt-0.5 list-disc space-y-0.5 pl-5">
                              {p.bullets.map((b, bi) => (
                                <li key={bi}>{b}</li>
                              ))}
                            </ul>
                          </div>
                          );
                        })}
                      </div>
                    </section>
                  )}

                  {/* 6. EDUCATION */}
                  {educationEntries.length > 0 && (
                    <section className="mt-4">
                      <h2 className={`mb-1.5 text-[11px] font-bold uppercase tracking-wider ${paperAccentText} ${templateId === "modern" ? "border-b border-slate-200 pb-0.5" : ""}`}>
                        Education
                      </h2>
                      <div className="space-y-1.5">
                        {educationEntries.map((edu, idx) => (
                          <div key={idx}>
                            <div className="flex flex-wrap justify-between gap-2">
                              <span className="font-bold">{edu.institution}</span>
                              {edu.dates && <span className="text-[11px] text-slate-600">{edu.dates}</span>}
                            </div>
                            {edu.degree && <div>{edu.degree}</div>}
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* 7. CERTIFICATIONS */}
                  {certificationEntries.length > 0 && (
                    <section className="mt-4">
                      <h2 className={`mb-1.5 text-[11px] font-bold uppercase tracking-wider ${paperAccentText} ${templateId === "modern" ? "border-b border-slate-200 pb-0.5" : ""}`}>
                        Certifications
                      </h2>
                      <div className="space-y-1">
                        {certificationEntries.map((cert, idx) => (
                          <div key={idx}>
                            <span className="font-bold">{cert.name}</span>
                            {cert.details && <span> &mdash; {cert.details}</span>}
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* 8. CUSTOM SECTIONS (Achievements, Awards, Open Source, Other) */}
                  {customSections.map((cs, csIdx) => (
                    <section key={`${cs.title}-${csIdx}`} className="mt-4">
                      <h2 className={`mb-1.5 text-[11px] font-bold uppercase tracking-wider ${paperAccentText} ${templateId === "modern" ? "border-b border-slate-200 pb-0.5" : ""}`}>
                        {cs.title}
                      </h2>
                      <ul className="list-disc space-y-0.5 pl-5">
                        {cs.items.map((it, ii) => (
                          <li key={ii}>{it}</li>
                        ))}
                      </ul>
                    </section>
                  ))}
                </div>
              </div>
            ) : (
              <Card padding="sm" className="overflow-hidden">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2 px-2 pt-1 text-[11px]">
                  <span className="inline-flex items-center gap-1.5 text-slate-600">
                    <span className="inline-block h-2.5 w-2.5 rounded-xs border border-emerald-400 bg-emerald-100" />
                    Highlighted text = newly added/edited for your review only (clean on Download &amp; Refer)
                  </span>
                  <button
                    type="button"
                    onClick={async () => {
                      const next = !showHighlights;
                      setShowHighlights(next);
                      if (data) await refreshPdfBlob(data.id, templateId, next);
                    }}
                    className={`rounded-lg border px-2 py-0.5 font-semibold transition ${
                      showHighlights
                        ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                        : "border-slate-200 bg-white text-slate-600"
                    }`}
                  >
                    Highlights: {showHighlights ? "On" : "Off"}
                  </button>
                </div>
                <div className="relative h-[74vh] w-full rounded-xl bg-slate-100">
                  {loadingPdf && (
                    <div className="absolute inset-0 z-10 flex items-center justify-center bg-white/70 text-xs font-semibold text-slate-600">
                      <Loader2 className="mr-2 h-4 w-4 animate-spin text-indigo-600" />
                      Rendering {TEMPLATES.find((t) => t.id === templateId)?.label} PDF...
                    </div>
                  )}
                  {pdfBlobUrl ? (
                    <iframe
                      title="Tailored Resume PDF Preview"
                      src={pdfBlobUrl}
                      className="h-full w-full rounded-xl border-0"
                    />
                  ) : (
                    <div className="flex h-full items-center justify-center text-xs text-slate-500">
                      PDF preview unavailable.
                    </div>
                  )}
                </div>
              </Card>
            )}
          </div>
        </div>
      )}

      <ProUpgradeModal
        open={proModalOpen}
        onClose={() => setProModalOpen(false)}
        onUpgraded={loadTailored}
        teaserScore={teaser?.score}
        missingCount={teaser?.count}
      />
    </div>
  );
}
