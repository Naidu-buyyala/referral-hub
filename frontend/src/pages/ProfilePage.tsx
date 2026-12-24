import { useEffect, useMemo, useState, type FormEvent } from "react";
import {
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Circle,
  FileText,
  Loader2,
  Plus,
  Save,
  Smartphone,
  Sparkles,
  Trash2,
  UploadCloud,
  Wallet,
  X,
} from "lucide-react";
import {
  AndroidLogo,
  AppleLogo,
  Badge,
  Card,
  EmptyState,
  MatchScoreRing,
  MobileAppDownloadModal,
  Modal,
  SkeletonCard,
  useMobileAppDownload,
  useToast,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import ProInviteCard from "../components/ProInviteCard";
import type {
  CandidateProfileOut,
  CandidateProfileUpdate,
  ResumeUploadResponse,
} from "../types/job";

interface ProfilePageProps {
  onNavigateToLogin: () => void;
  onNavigateToJobs: () => void;
  onAccountDeleted?: () => void;
}

export default function ProfilePage({
  onNavigateToLogin,
  onNavigateToJobs,
  onAccountDeleted,
}: ProfilePageProps) {
  const { user, loading: authLoading, authFetch, refreshUser, logout } = useAuth();
  const { pushToast } = useToast();
  const appDl = useMobileAppDownload();

  const [profile, setProfile] = useState<CandidateProfileOut | null>(null);
  const [headline, setHeadline] = useState("");
  const [currentCompany, setCurrentCompany] = useState("");
  const [experienceYears, setExperienceYears] = useState("0");
  const [currentLocation, setCurrentLocation] = useState("");
  const [preferredLocations, setPreferredLocations] = useState<string[]>([]);
  const [currentSalaryLpa, setCurrentSalaryLpa] = useState("");
  const [expectedSalaryLpa, setExpectedSalaryLpa] = useState("");
  const [skills, setSkills] = useState<string[]>([]);
  const [skillInput, setSkillInput] = useState("");
  const [linkedinUrl, setLinkedinUrl] = useState("");
  const [githubUrl, setGithubUrl] = useState("");
  const [portfolioUrl, setPortfolioUrl] = useState("");
  const [bioPitch, setBioPitch] = useState("");

  const [saving, setSaving] = useState(false);
  const [uploadingResume, setUploadingResume] = useState(false);
  const [autoFilling, setAutoFilling] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [showResumeText, setShowResumeText] = useState(false);
  const [detectedSkillsBanner, setDetectedSkillsBanner] = useState<string[]>([]);
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [deletingAccount, setDeletingAccount] = useState(false);

  function hydrateForm(p: CandidateProfileOut) {
    setProfile(p);
    setHeadline(p.headline ?? "");
    setCurrentCompany(p.current_company ?? "");
    setExperienceYears(String(p.total_experience_years ?? 0));
    setCurrentLocation(p.current_location ?? "");
    setPreferredLocations(p.preferred_locations ?? []);
    setCurrentSalaryLpa(
      p.current_salary_lpa != null ? String(p.current_salary_lpa) : ""
    );
    setExpectedSalaryLpa(
      p.expected_salary_lpa != null ? String(p.expected_salary_lpa) : ""
    );
    setSkills(p.skills ?? []);
    setLinkedinUrl(p.linkedin_url ?? "");
    setGithubUrl(p.github_url ?? "");
    setPortfolioUrl(p.portfolio_url ?? "");
    setBioPitch(p.bio_pitch ?? "");
  }

  useEffect(() => {
    if (!user) return;
    if (user.candidate_profile) {
      hydrateForm(user.candidate_profile);
    }
    let active = true;
    async function loadProfile() {
      const res = await authFetch("/api/v1/profile/me");
      if (res.ok && active) {
        const data: CandidateProfileOut = await res.json();
        hydrateForm(data);
      }
    }
    loadProfile();
    return () => {
      active = false;
    };
  }, [user?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const checklist = useMemo(
    () => [
      {
        label: "Upload PDF Resume",
        pts: 25,
        done: Boolean(profile?.resume_filename),
      },
      {
        label: "Add 3+ Technical Skills",
        pts: 15,
        done: skills.length >= 3,
      },
      {
        label: "Add Professional Headline",
        pts: 10,
        done: headline.trim().length >= 5,
      },
      {
        label: "Add Current Company",
        pts: 10,
        done: currentCompany.trim().length >= 2,
      },
      {
        label: "Set Experience Years (>0)",
        pts: 10,
        done: Number(experienceYears) > 0,
      },
      {
        label: "Set Current City",
        pts: 10,
        done: currentLocation.trim().length >= 2,
      },
      {
        label: "Add LinkedIn URL",
        pts: 10,
        done: linkedinUrl.trim().startsWith("http"),
      },
      {
        label: "Write Default Referral Pitch",
        pts: 10,
        done: bioPitch.trim().length >= 20,
      },
    ],
    [
      profile?.resume_filename,
      skills,
      headline,
      currentCompany,
      experienceYears,
      currentLocation,
      preferredLocations,
      linkedinUrl,
      bioPitch,
    ]
  );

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
          title="Sign in to build your Candidate Profile"
          description="Reach at least 80% profile completion (including your PDF resume & core skills) to unlock verified employee referrals."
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

  function addSkillToken() {
    const cleaned = skillInput.trim();
    if (!cleaned) return;
    if (!skills.some((s) => s.toLowerCase() === cleaned.toLowerCase())) {
      setSkills([...skills, cleaned]);
    }
    setSkillInput("");
  }

  async function handleAutofillFromResume() {
    setAutoFilling(true);
    try {
      const res = await authFetch("/api/v1/profile/autofill-from-resume", {
        method: "POST",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || "Could not auto-fill from resume");
      }
      const data: { profile: CandidateProfileOut; updated_fields: string[] } =
        await res.json();
      hydrateForm(data.profile);
      await refreshUser();
      pushToast({
        type: "success",
        title: "Profile Auto-Filled from Resume",
        description: `Updated ${data.updated_fields.length} fields (${data.updated_fields.join(", ")}). Completion: ${data.profile.completion_percentage}%.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Auto-Fill Failed",
        description:
          err instanceof Error ? err.message : "Could not auto-fill profile.",
      });
    } finally {
      setAutoFilling(false);
    }
  }

  async function handleSaveProfile(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      const body: CandidateProfileUpdate = {
        headline: headline || null,
        current_company: currentCompany || null,
        total_experience_years: Number(experienceYears) || 0,
        current_location: currentLocation || null,
        preferred_locations: preferredLocations,
        current_salary_lpa: currentSalaryLpa.trim()
          ? Number(currentSalaryLpa)
          : null,
        expected_salary_lpa: expectedSalaryLpa.trim()
          ? Number(expectedSalaryLpa)
          : null,
        skills,
        linkedin_url: linkedinUrl || null,
        github_url: githubUrl || null,
        portfolio_url: portfolioUrl || null,
        bio_pitch: bioPitch || null,
      };
      const res = await authFetch("/api/v1/profile/me", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || "Failed to save profile");
      }
      const updated: CandidateProfileOut = await res.json();
      hydrateForm(updated);
      await refreshUser();
      pushToast({
        type: "success",
        title: "Profile Saved",
        description: `Completion score is now ${updated.completion_percentage}%${
          updated.meets_referral_gate ? " — Referral gate unlocked!" : ""
        }`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Could Not Save Profile",
        description: err instanceof Error ? err.message : "Failed to save profile",
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleResumeFile(file: File) {
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      pushToast({
        type: "error",
        title: "Unsupported File Format",
        description: "Please upload a PDF document (.pdf, max 5 MB).",
      });
      return;
    }
    setUploadingResume(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await authFetch("/api/v1/profile/resume", {
        method: "POST",
        body: formData,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || "Resume upload failed");
      }
      const data: ResumeUploadResponse = await res.json();
      hydrateForm(data.profile);
      setDetectedSkillsBanner(data.detected_skills);
      await refreshUser();
      pushToast({
        type: "success",
        title: "Resume Parsed Successfully",
        description: `Extracted ${data.extracted_chars.toLocaleString()} characters. Profile completion: ${data.profile.completion_percentage}%.`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Resume Upload Failed",
        description: err instanceof Error ? err.message : "Failed to upload resume",
      });
    } finally {
      setUploadingResume(false);
    }
  }

  const pct = profile?.completion_percentage ?? 0;
  const meetsGate = pct >= 80;

  return (
    <div className="mx-auto max-w-6xl space-y-5 px-4 py-6 sm:px-6 lg:px-8">
      <ProInviteCard />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left Sticky Completion Gauge & Checklist */}
        <aside className="lg:col-span-4">
          <Card padding="lg" className="sticky top-24 space-y-5">
            <div className="flex items-center gap-4">
              <MatchScoreRing
                score={pct}
                size={96}
                strokeWidth={9}
                label={meetsGate ? "Unlocked" : "Profile"}
              />
              <div>
                <h1 className="font-heading text-lg font-extrabold text-slate-950">
                  {user.full_name}
                </h1>
                <p className="text-xs text-slate-500">{user.email}</p>
                <div className="mt-2">
                  {meetsGate ? (
                    <Badge variant="emerald">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Referral Gate Unlocked
                    </Badge>
                  ) : (
                    <Badge variant="amber">
                      Needs {80 - pct}% more for 80% gate
                    </Badge>
                  )}
                </div>
              </div>
            </div>

            {meetsGate && (
              <button
                type="button"
                onClick={onNavigateToJobs}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700"
              >
                Explore Verified Jobs
                <ArrowRight className="h-4 w-4" />
              </button>
            )}

            <div className="border-t border-slate-100 pt-4">
              <div className="flex items-center justify-between rounded-xl border border-indigo-200 bg-indigo-50/70 px-3.5 py-2.5">
                <span className="flex items-center gap-2 text-xs font-semibold text-indigo-900">
                  <Wallet className="h-4 w-4 text-indigo-600" />
                  ReferHub Wallet Credits
                </span>
                <span className="font-mono text-sm font-extrabold text-indigo-700 tabular-nums">
                  ₹{(user.wallet_credits_inr ?? 0).toLocaleString()}
                </span>
              </div>
              <p className="mt-1.5 text-[11px] text-slate-400">
                Reusable across Web, Android, and iOS whenever an escrow expires.
              </p>
            </div>

            <div className="border-t border-slate-100 pt-4">
              <h2 className="text-xs font-bold tracking-wider text-slate-500 uppercase">
                Completion Checklist
              </h2>
              <ul className="mt-3 space-y-2">
                {checklist.map((item) => (
                  <li
                    key={item.label}
                    className="flex items-center justify-between text-xs"
                  >
                    <span
                      className={`flex items-center gap-2 ${
                        item.done ? "font-medium text-slate-800" : "text-slate-500"
                      }`}
                    >
                      {item.done ? (
                        <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                      ) : (
                        <Circle className="h-4 w-4 shrink-0 text-slate-300" />
                      )}
                      {item.label}
                    </span>
                    <span
                      className={`font-mono text-[11px] font-semibold tabular-nums ${
                        item.done ? "text-emerald-600" : "text-indigo-600"
                      }`}
                    >
                      +{item.pts}%
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </Card>
        </aside>

        {/* Right Form Sections */}
        <div className="space-y-6 lg:col-span-8">
          <form onSubmit={handleSaveProfile} className="space-y-6">
            {/* Section 1: Basic Info & Headline */}
            <Card padding="lg" className="space-y-4">
              <div>
                <h2 className="font-heading text-base font-bold text-slate-900">
                  Basic Info &amp; Headline
                </h2>
                <p className="text-xs text-slate-500">
                  Shown to verified referrers when evaluating your request.
                </p>
              </div>

              <div>
                <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                  Professional Headline
                </label>
                <input
                  type="text"
                  value={headline}
                  onChange={(e) => setHeadline(e.target.value)}
                  placeholder="e.g. Senior Backend Engineer | Python, FastAPI & Distributed Systems"
                  className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    Current Company
                  </label>
                  <input
                    type="text"
                    value={currentCompany}
                    onChange={(e) => setCurrentCompany(e.target.value)}
                    placeholder="e.g. Flipkart"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    Experience (Yrs)
                  </label>
                  <input
                    type="number"
                    step="0.5"
                    min="0"
                    max="50"
                    value={experienceYears}
                    onChange={(e) => setExperienceYears(e.target.value)}
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 font-mono text-sm text-slate-900 tabular-nums focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    Current City
                  </label>
                  <input
                    type="text"
                    value={currentLocation}
                    onChange={(e) => setCurrentLocation(e.target.value)}
                    placeholder="e.g. Bengaluru"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    Current Salary (LPA){" "}
                    <span className="font-normal normal-case text-slate-400">
                      (Optional)
                    </span>
                  </label>
                  <input
                    type="number"
                    step="0.5"
                    min="0"
                    max="500"
                    value={currentSalaryLpa}
                    onChange={(e) => setCurrentSalaryLpa(e.target.value)}
                    placeholder="e.g. 12"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 font-mono text-sm text-slate-900 tabular-nums focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    Expected Salary (LPA){" "}
                    <span className="font-normal normal-case text-slate-400">
                      (Optional)
                    </span>
                  </label>
                  <input
                    type="number"
                    step="0.5"
                    min="0"
                    max="500"
                    value={expectedSalaryLpa}
                    onChange={(e) => setExpectedSalaryLpa(e.target.value)}
                    placeholder="e.g. 18"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 font-mono text-sm text-slate-900 tabular-nums focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    LinkedIn URL
                  </label>
                  <input
                    type="url"
                    value={linkedinUrl}
                    onChange={(e) => setLinkedinUrl(e.target.value)}
                    placeholder="https://linkedin.com/in/..."
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    GitHub URL
                  </label>
                  <input
                    type="url"
                    value={githubUrl}
                    onChange={(e) => setGithubUrl(e.target.value)}
                    placeholder="https://github.com/..."
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    Portfolio URL
                  </label>
                  <input
                    type="url"
                    value={portfolioUrl}
                    onChange={(e) => setPortfolioUrl(e.target.value)}
                    placeholder="https://your-site.dev"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
              </div>
            </Card>

            {/* Section 2: Skills & Referral Pitch */}
            <Card padding="lg" className="space-y-4">
              <div>
                <h2 className="font-heading text-base font-bold text-slate-900">
                  Skills &amp; Pitch
                </h2>
                <p className="text-xs text-slate-500">
                  Powers your match score against verified Tier-1 openings.
                </p>
              </div>

              <div>
                <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                  Technical Skills (3+ Recommended)
                </label>
                <div className="mt-1.5 flex gap-2">
                  <input
                    type="text"
                    value={skillInput}
                    onChange={(e) => setSkillInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        addSkillToken();
                      }
                    }}
                    placeholder="Type a skill (Python, React, Kubernetes) and press Enter"
                    className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={addSkillToken}
                    className="inline-flex items-center gap-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Add
                  </button>
                </div>
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {skills.map((skill) => (
                    <Badge key={skill} variant="indigo" className="rounded-lg py-1">
                      {skill}
                      <button
                        type="button"
                        onClick={() => setSkills(skills.filter((s) => s !== skill))}
                        className="ml-0.5 text-indigo-400 hover:text-indigo-800"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </Badge>
                  ))}
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                  Default Referral Pitch
                </label>
                <textarea
                  rows={3}
                  value={bioPitch}
                  onChange={(e) => setBioPitch(e.target.value)}
                  placeholder="Highlight your impact, scale metrics, and target roles (min 20 chars)..."
                  className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>

              <div className="flex justify-end border-t border-slate-100 pt-4">
                <button
                  type="submit"
                  disabled={saving}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
                >
                  {saving ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Saving Profile...
                    </>
                  ) : (
                    <>
                      <Save className="h-4 w-4" />
                      Save Profile Changes
                    </>
                  )}
                </button>
              </div>
            </Card>
          </form>

          {/* Section 3: Resume Upload Dropzone */}
          <Card padding="lg" className="space-y-4">
            <div>
              <h2 className="font-heading text-base font-bold text-slate-900">
                Resume PDF Upload &amp; Skill Extraction
              </h2>
              <p className="text-xs text-slate-500">
                Upload a PDF (max 5 MB). Extracted text powers accurate match scoring.
              </p>
            </div>

            <label
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                const dropped = e.dataTransfer.files?.[0];
                if (dropped) handleResumeFile(dropped);
              }}
              className={`flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-10 text-center transition ${
                isDragging
                  ? "border-indigo-500 bg-indigo-50"
                  : "border-slate-300 bg-slate-50/70 hover:border-indigo-400 hover:bg-slate-100/70"
              }`}
            >
              {uploadingResume ? (
                <>
                  <Loader2 className="h-9 w-9 animate-spin text-indigo-600" />
                  <p className="mt-2.5 text-sm font-semibold text-slate-700">
                    Parsing PDF &amp; detecting skills...
                  </p>
                </>
              ) : (
                <>
                  <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
                    <UploadCloud className="h-6 w-6" />
                  </div>
                  <p className="mt-3 text-sm font-bold text-slate-900">
                    Drag &amp; drop your PDF resume here
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    or click to browse local files (.pdf, max 5 MB)
                  </p>
                </>
              )}
              <input
                type="file"
                accept=".pdf,application/pdf"
                className="hidden"
                onChange={(e) => {
                  const chosen = e.target.files?.[0];
                  if (chosen) handleResumeFile(chosen);
                }}
              />
            </label>

            {profile?.resume_filename && (
              <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5 text-sm font-semibold text-slate-800">
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-rose-100 text-rose-700">
                      <FileText className="h-4 w-4" />
                    </div>
                    <span className="truncate">{profile.resume_filename}</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={handleAutofillFromResume}
                      disabled={autoFilling}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
                    >
                      {autoFilling ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="h-3.5 w-3.5" />
                      )}
                      {autoFilling
                        ? "Auto-filling..."
                        : "Auto-fill Complete Profile"}
                    </button>
                    <Badge variant="emerald">Parsed &amp; Indexed</Badge>
                  </div>
                </div>

                {profile.resume_extracted_text && (
                  <div className="mt-3">
                    <button
                      type="button"
                      onClick={() => setShowResumeText((v) => !v)}
                      className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:text-indigo-800"
                    >
                      {showResumeText ? (
                        <>
                          Hide Extracted Text <ChevronUp className="h-3.5 w-3.5" />
                        </>
                      ) : (
                        <>
                          Preview Extracted Text <ChevronDown className="h-3.5 w-3.5" />
                        </>
                      )}
                    </button>

                    {showResumeText && (
                      <pre className="mt-2.5 max-h-60 overflow-y-auto rounded-xl border border-slate-200 bg-white p-3.5 font-mono text-xs whitespace-pre-wrap text-slate-700">
                        {profile.resume_extracted_text}
                      </pre>
                    )}
                  </div>
                )}
              </div>
            )}

            {detectedSkillsBanner.length > 0 && (
              <div className="rounded-2xl border border-indigo-200 bg-indigo-50/70 p-4">
                <div className="flex items-center gap-1.5 text-xs font-bold text-indigo-900">
                  <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
                  Auto-detected skills added from your resume:
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {detectedSkillsBanner.map((s) => (
                    <Badge key={s} variant="indigo" className="rounded-md bg-white">
                      {s}
                    </Badge>
                  ))}
                </div>
              </div>
            )}
          </Card>

          {/* Mobile Web-Only App Download Card */}
          {!appDl.isNative && (
            <Card padding="lg" className="border-indigo-200/80 bg-indigo-50/40 md:hidden">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white">
                  <Smartphone className="h-5 w-5" />
                </div>
                <div className="min-w-0 flex-1">
                  <h2 className="font-heading text-sm font-bold text-slate-900">
                    Get the ReferHub Mobile App
                  </h2>
                  <p className="mt-0.5 text-xs text-slate-600">
                    Install on Android or add to your iPhone Home Screen for one-tap SLA tracking.
                  </p>
                  <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <button
                      type="button"
                      onClick={appDl.handleAndroidClick}
                      className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-800"
                    >
                      <AndroidLogo className="h-4 w-4 text-emerald-600" />
                      Download Android (.APK)
                    </button>
                    <button
                      type="button"
                      onClick={appDl.handleIosClick}
                      className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-3 py-2 text-xs font-semibold text-white"
                    >
                      <AppleLogo className="h-4 w-4 text-white" />
                      Install on iOS (Apple)
                    </button>
                  </div>
                </div>
              </div>
            </Card>
          )}

          {/* Danger Zone — App Store & Play Store Account Deletion */}
          <Card padding="lg" className="border-rose-200 bg-rose-50/40">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="font-heading text-base font-bold text-rose-950">
                  Danger Zone — Delete Account
                </h2>
                <p className="mt-0.5 text-xs text-rose-800/80">
                  Permanently purge your personal data, resume, corporate verification,
                  and revoke all active sessions. Blocked only while an escrow referral
                  is currently in flight.
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setDeleteConfirmText("");
                  setDeleteModalOpen(true);
                }}
                className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl border border-rose-300 bg-white px-4 py-2 text-xs font-semibold text-rose-700 transition hover:bg-rose-600 hover:text-white"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Delete Account
              </button>
            </div>
          </Card>
        </div>
      </div>

      <Modal
        open={deleteModalOpen}
        onClose={() => !deletingAccount && setDeleteModalOpen(false)}
        maxWidthClass="max-w-md"
        title="Permanently Delete ReferHub Account"
        subtitle="This action cannot be undone"
      >
        <div className="space-y-4">
          <p className="text-sm text-slate-600">
            All personal details (name, email, phone, resume file, skills, and UPI/work
            verification data) will be erased immediately.
          </p>
          <div>
            <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
              Type <span className="font-mono text-rose-700">DELETE</span> to confirm
            </label>
            <input
              type="text"
              value={deleteConfirmText}
              onChange={(e) => setDeleteConfirmText(e.target.value)}
              placeholder="DELETE"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 font-mono text-sm text-slate-900 focus:border-rose-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={deletingAccount}
              onClick={() => setDeleteModalOpen(false)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleteConfirmText.trim() !== "DELETE" || deletingAccount}
              onClick={async () => {
                setDeletingAccount(true);
                try {
                  const res = await authFetch("/api/v1/users/me", {
                    method: "DELETE",
                  });
                  const data = await res.json().catch(() => ({}));
                  if (!res.ok) {
                    throw new Error(data?.detail || "Could not delete account");
                  }
                  setDeleteModalOpen(false);
                  logout();
                  pushToast({
                    type: "info",
                    title: "Account Deleted",
                    description:
                      data?.message || "Your account and personal data were purged.",
                  });
                  onAccountDeleted?.();
                } catch (err) {
                  pushToast({
                    type: "error",
                    title: "Deletion Blocked",
                    description:
                      err instanceof Error ? err.message : "Could not delete account",
                  });
                } finally {
                  setDeletingAccount(false);
                }
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-rose-700 disabled:opacity-50"
            >
              {deletingAccount ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Trash2 className="h-3.5 w-3.5" />
              )}
              Permanently Delete
            </button>
          </div>
        </div>
      </Modal>

      <MobileAppDownloadModal
        open={appDl.modalOpen}
        onClose={() => appDl.setModalOpen(false)}
        initialTab={appDl.initialTab}
        apkStatus={appDl.apkStatus}
      />
    </div>
  );
}
