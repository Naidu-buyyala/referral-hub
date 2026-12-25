import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  AlertCircle,
  Calendar,
  CalendarPlus,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  Loader2,
  MapPin,
  Plus,
  Search,
  Sparkles,
  UserCheck,
  X,
} from "lucide-react";
import WalkinDrivePass, {
  buildGoogleCalendarUrl,
  downloadDriveIcs,
  formatWalkinDateLabel,
} from "../components/WalkinDrivePass";
import {
  Badge,
  Card,
  CompanyLogo,
  EmptyState,
  Modal,
  SkeletonCard,
  useToast,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { apiUrl } from "../services/apiBase";
import type {
  JobCardOut,
  JobDetailOut,
  PaginatedJobsResponse,
} from "../types/job";

const WALKIN_CITIES = [
  "All Cities",
  "Bengaluru",
  "Hyderabad",
  "Pune",
  "Chennai",
  "NCR",
  "Gurugram",
  "Noida",
  "Delhi",
  "Mumbai",
  "Kolkata",
  "Ahmedabad",
  "Kochi",
  "Coimbatore",
  "Jaipur",
  "Indore",
  "Chandigarh",
] as const;

const WALKIN_CATEGORIES = [
  "All Categories",
  "Software & IT",
  "QA & Testing",
  "Data & AI",
  "Cloud & Infra",
  "Operations & Support",
  "Finance & Business",
] as const;

const EXPERIENCE_PRESETS = [
  { id: "all", label: "Any Exp", expMin: undefined, expMax: undefined },
  { id: "0-2", label: "0–2 yrs", expMin: 0, expMax: 2 },
  { id: "2-5", label: "2–5 yrs", expMin: 2, expMax: 5 },
  { id: "5-8", label: "5–8 yrs", expMin: 5, expMax: 8 },
  { id: "8+", label: "8+ yrs", expMin: 8, expMax: undefined },
] as const;

export default function WalkInInterviewsPage({
  onNavigateToLogin,
}: {
  onNavigateToLogin?: () => void;
}) {
  const { user, authFetch } = useAuth();
  const { pushToast } = useToast();
  const searchRef = useRef<HTMLInputElement>(null);

  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [selectedCity, setSelectedCity] = useState<string>("All Cities");
  const [selectedCategory, setSelectedCategory] = useState<string>("All Categories");
  const [selectedExp, setSelectedExp] = useState<string>("all");
  const [page, setPage] = useState(1);
  const [reloadTick, setReloadTick] = useState(0);

  const [data, setData] = useState<PaginatedJobsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [detailDrive, setDetailDrive] = useState<JobDetailOut | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [togglingAttendId, setTogglingAttendId] = useState<string | null>(null);

  // Community "Share a Walk-in Drive" modal state
  const [shareOpen, setShareOpen] = useState(false);
  const [shareMode, setShareMode] = useState<"paste" | "manual">("paste");
  const [shareRawText, setShareRawText] = useState("");
  const [shareSourceUrl, setShareSourceUrl] = useState("");
  const [shareCompany, setShareCompany] = useState("");
  const [shareTitle, setShareTitle] = useState("");
  const [shareDate, setShareDate] = useState("");
  const [shareSlot, setShareSlot] = useState("10:00 AM - 2:00 PM IST");
  const [shareCity, setShareCity] = useState("Bengaluru");
  const [shareVenue, setShareVenue] = useState("");
  const [sharePoc, setSharePoc] = useState("");
  const [shareExp, setShareExp] = useState("");
  const [shareCategory, setShareCategory] = useState("Software & IT");
  const [shareSubmitting, setShareSubmitting] = useState(false);
  const [shareError, setShareError] = useState<string | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => {
      setDebouncedQuery(searchInput.trim());
    }, 220);
    return () => window.clearTimeout(t);
  }, [searchInput]);

  useEffect(() => {
    setPage(1);
  }, [debouncedQuery, selectedCity, selectedCategory, selectedExp]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    async function loadWalkins() {
      setLoading(true);
      setErrorMsg(null);
      try {
        const params = new URLSearchParams();
        if (debouncedQuery) params.set("q", debouncedQuery);
        if (selectedCity !== "All Cities") params.set("city", selectedCity);
        if (selectedCategory !== "All Categories") {
          params.set("category", selectedCategory);
        }

        const exp = EXPERIENCE_PRESETS.find((e) => e.id === selectedExp);
        if (exp?.expMin !== undefined) params.set("exp_min", String(exp.expMin));
        if (exp?.expMax !== undefined) params.set("exp_max", String(exp.expMax));

        params.set("page", String(page));
        params.set("page_size", "24");

        const path = `/api/v1/walkins?${params.toString()}`;
        const res = user
          ? await authFetch(path, { signal: controller.signal })
          : await fetch(apiUrl(path), { signal: controller.signal });
        if (!res.ok) {
          throw new Error(`Could not load walk-in drives (HTTP ${res.status})`);
        }
        const json: PaginatedJobsResponse = await res.json();
        if (active) setData(json);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (active) {
          setErrorMsg(
            err instanceof Error ? err.message : "Failed to load walk-in drives."
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    loadWalkins();
    return () => {
      active = false;
      controller.abort();
    };
  }, [debouncedQuery, selectedCity, selectedCategory, selectedExp, page, reloadTick, user, authFetch]);

  async function openDriveDetail(driveId: string) {
    setLoadingDetail(true);
    try {
      const path = `/api/v1/walkins/${driveId}`;
      const res = user ? await authFetch(path) : await fetch(apiUrl(path));
      if (res.ok) {
        const detail: JobDetailOut = await res.json();
        setDetailDrive(detail);
      }
    } finally {
      setLoadingDetail(false);
    }
  }

  async function handleToggleAttend(driveId: string) {
    if (!user) {
      pushToast({
        type: "info",
        title: "Sign in to mark attendance",
        description: "Log in with your ReferHub account to RSVP 'I'm Attending'.",
      });
      onNavigateToLogin?.();
      return;
    }
    setTogglingAttendId(driveId);
    try {
      const res = await authFetch(`/api/v1/walkins/${driveId}/attend`, {
        method: "POST",
      });
      const payload = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(payload?.detail || "Could not update attendance");
      }
      const nextCount = Number(payload.attendee_count ?? 0);
      const nextAttending = Boolean(payload.user_attending);
      setData((prev) =>
        prev
          ? {
              ...prev,
              items: prev.items.map((item) =>
                item.id === driveId
                  ? { ...item, attendee_count: nextCount, user_attending: nextAttending }
                  : item
              ),
            }
          : prev
      );
      setDetailDrive((prev) =>
        prev && prev.id === driveId
          ? { ...prev, attendee_count: nextCount, user_attending: nextAttending }
          : prev
      );
      pushToast({
        type: "success",
        title: nextAttending ? "Marked as Attending" : "Attendance Removed",
        description: nextAttending
          ? `${nextCount} ${nextCount === 1 ? "candidate is" : "candidates are"} attending this drive.`
          : "Removed from your attending list.",
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "RSVP Failed",
        description: err instanceof Error ? err.message : "Could not update attendance.",
      });
    } finally {
      setTogglingAttendId(null);
    }
  }

  const hasFilters = useMemo(
    () =>
      Boolean(
        debouncedQuery ||
          selectedCity !== "All Cities" ||
          selectedCategory !== "All Categories" ||
          selectedExp !== "all"
      ),
    [debouncedQuery, selectedCity, selectedCategory, selectedExp]
  );

  async function handleShareSubmit(e: FormEvent) {
    e.preventDefault();
    setShareSubmitting(true);
    setShareError(null);
    try {
      const payload =
        shareMode === "paste"
          ? {
              mode: "paste",
              raw_post_text: shareRawText.trim(),
              source_post_url: shareSourceUrl.trim() || null,
            }
          : {
              mode: "manual",
              company_name: shareCompany.trim(),
              title: shareTitle.trim(),
              walkin_date: shareDate || null,
              walkin_time_slot: shareSlot.trim() || null,
              walkin_city: shareCity.trim(),
              walkin_venue: shareVenue.trim(),
              walkin_poc_details: sharePoc.trim() || null,
              experience_range: shareExp.trim() || null,
              category: shareCategory,
              source_post_url: shareSourceUrl.trim() || null,
            };

      const res = await authFetch("/api/v1/walkins/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(json?.detail || `Submission failed (HTTP ${res.status})`);
      }
      pushToast({
        type: json.published ? "success" : "info",
        title: json.published
          ? "Walk-in Drive Published"
          : "Walk-in Submitted for Review",
        description: json.message,
      });
      setShareOpen(false);
      setShareRawText("");
      setShareSourceUrl("");
      setShareCompany("");
      setShareTitle("");
      setShareVenue("");
      setSharePoc("");
      if (json.published) {
        setReloadTick((t) => t + 1);
      }
    } catch (err) {
      setShareError(err instanceof Error ? err.message : "Could not submit drive");
    } finally {
      setShareSubmitting(false);
    }
  }

  function buildMapsUrl(job: JobCardOut): string {
    const q = encodeURIComponent(
      [job.walkin_venue, job.walkin_city, "India"].filter(Boolean).join(", ")
    );
    return `https://www.google.com/maps/search/?api=1&query=${q}`;
  }

  return (
    <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 lg:px-8">
      {/* Free Community Banner + Filters */}
      <Card padding="md" className="border-emerald-200/80 bg-gradient-to-br from-emerald-50/50 via-white to-amber-50/40">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-100/80 px-2.5 py-0.5 text-[11px] font-extrabold tracking-wide text-emerald-800 uppercase">
              <Sparkles className="h-3 w-3" />
              100% Free • Direct Walk-in Community Feed
            </div>
            <h1 className="mt-2 font-heading text-xl font-extrabold tracking-tight text-slate-950 sm:text-2xl">
              Walk-in Interviews Across India
            </h1>
            <p className="mt-0.5 text-xs text-slate-600 sm:text-sm">
              Verified upcoming in-person hiring drives with exact office addresses, reporting time windows, and document checklists. No login or referral fee required.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 self-start sm:self-center">
            <Badge variant="emerald" className="px-3 py-1.5 font-mono text-xs font-bold tabular-nums">
              {(data?.total ?? 0).toLocaleString()} upcoming drives
            </Badge>
            <button
              type="button"
              onClick={() => {
                if (!user) {
                  if (onNavigateToLogin) {
                    onNavigateToLogin();
                  } else {
                    window.location.assign("/login");
                  }
                  return;
                }
                setShareError(null);
                setShareOpen(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-amber-700"
            >
              <Plus className="h-3.5 w-3.5" />
              Share a Walk-in Drive
            </button>
          </div>
        </div>

        {/* Search & Experience Filter */}
        <div className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              ref={searchRef}
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search company, role, venue landmark, or skill..."
              className="w-full rounded-xl border border-slate-200 bg-white py-2.5 pr-10 pl-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none"
            />
            {searchInput && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => {
                  setSearchInput("");
                  setDebouncedQuery("");
                }}
                className="absolute top-1/2 right-3 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {EXPERIENCE_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                onClick={() => setSelectedExp(preset.id)}
                className={`rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                  selectedExp === preset.id
                    ? "border-indigo-600 bg-indigo-600 text-white shadow-2xs"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {preset.label}
              </button>
            ))}
          </div>
        </div>

        {/* City Quick Filter Pills */}
        <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-200/70 pt-3">
          <span className="inline-flex items-center gap-1 text-[11px] font-bold tracking-wider text-slate-500 uppercase">
            <MapPin className="h-3 w-3 text-emerald-600" />
            City:
          </span>
          {WALKIN_CITIES.map((city) => {
            const active = selectedCity === city;
            return (
              <button
                key={city}
                type="button"
                onClick={() => setSelectedCity(city)}
                className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${
                  active
                    ? "border-emerald-600 bg-emerald-600 text-white shadow-2xs"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {city}
              </button>
            );
          })}
          {hasFilters && (
            <button
              type="button"
              onClick={() => {
                setSearchInput("");
                setDebouncedQuery("");
                setSelectedCity("All Cities");
                setSelectedCategory("All Categories");
                setSelectedExp("all");
              }}
              className="ml-auto text-xs font-semibold text-slate-500 hover:text-slate-900 hover:underline"
            >
              Reset filters
            </button>
          )}
        </div>

        {/* Category Filter Pills */}
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2.5">
          <span className="text-[11px] font-bold tracking-wider text-slate-500 uppercase">
            Domain:
          </span>
          {WALKIN_CATEGORIES.map((cat) => {
            const active = selectedCategory === cat;
            return (
              <button
                key={cat}
                type="button"
                onClick={() => setSelectedCategory(cat)}
                className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition ${
                  active
                    ? "border-indigo-600 bg-indigo-600 text-white shadow-2xs"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {cat}
              </button>
            );
          })}
        </div>
      </Card>

      {errorMsg && (
        <div className="mt-5 flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Walk-in Drives List */}
      <div className="mt-6">
        {loading ? (
          <div className="space-y-4">
            <SkeletonCard rows={4} />
          </div>
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            title="No verified upcoming walk-in drives match your filters"
            description="Check back soon or reset your city and experience filters to browse all scheduled in-person drives across India."
            action={
              hasFilters ? (
                <button
                  type="button"
                  onClick={() => {
                    setSearchInput("");
                    setDebouncedQuery("");
                    setSelectedCity("All Cities");
                    setSelectedCategory("All Categories");
                    setSelectedExp("all");
                  }}
                  className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  Show All Upcoming Walk-ins
                </button>
              ) : undefined
            }
          />
        ) : (
          <div className="space-y-4">
            {data.items.map((drive) => (
              <Card key={drive.id} interactive padding="md">
                <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                  <div className="min-w-0 flex-1 space-y-2.5">
                    {/* Top row */}
                    <div className="flex flex-wrap items-center gap-2">
                      <CompanyLogo companyName={drive.company_name} size="md" />
                      <span className="text-xs font-bold text-slate-900">
                        {drive.company_name}
                      </span>
                      <Badge variant="emerald" className="py-0.5 text-[11px] font-bold">
                        100% Free • Direct Walk-in
                      </Badge>
                      {drive.walkin_city && (
                        <Badge variant="amber" className="py-0.5 text-[11px] font-semibold">
                          <MapPin className="h-3 w-3" />
                          {drive.walkin_city}
                        </Badge>
                      )}
                    </div>

                    {/* Title */}
                    <h2 className="font-heading text-base font-bold tracking-tight text-slate-950 sm:text-lg">
                      <button
                        type="button"
                        onClick={() => openDriveDetail(drive.id)}
                        className="text-left transition hover:text-indigo-700"
                      >
                        {drive.title}
                      </button>
                    </h2>

                    {/* Drive Date, Time & Physical Venue */}
                    <div className="space-y-1.5 rounded-xl border border-amber-200/80 bg-amber-50/60 p-3 text-xs text-slate-800">
                      <div className="flex flex-wrap items-center gap-3">
                        <span className="inline-flex items-center gap-1.5 font-mono font-bold text-amber-800">
                          <Calendar className="h-3.5 w-3.5 text-amber-600" />
                          {formatWalkinDateLabel(drive.walkin_date)}
                        </span>
                        {drive.walkin_time_slot && (
                          <span className="inline-flex items-center gap-1 font-mono font-semibold text-slate-700">
                            <Clock className="h-3.5 w-3.5 text-indigo-600" />
                            {drive.walkin_time_slot}
                          </span>
                        )}
                      </div>
                      {drive.walkin_venue && (
                        <p className="flex items-start gap-1.5 text-xs font-medium text-slate-700">
                          <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-500" />
                          <span>{drive.walkin_venue}</span>
                        </p>
                      )}
                      {drive.walkin_poc_details && (
                        <p className="flex items-center gap-1.5 font-mono text-[11px] text-emerald-800">
                          <UserCheck className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                          <span>HR / POC: {drive.walkin_poc_details}</span>
                        </p>
                      )}
                    </div>

                    {/* Metadata & Skills */}
                    <div className="flex flex-wrap items-center gap-1.5 text-xs">
                      {drive.experience_label && (
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                          Exp: {drive.experience_label}
                        </span>
                      )}
                      <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                        {drive.walkin_category || drive.normalized_role}
                      </span>
                      {drive.skills.slice(0, 4).map((skill) => (
                        <span
                          key={skill}
                          className="rounded-md border border-slate-200/80 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700"
                        >
                          {skill}
                        </span>
                      ))}
                    </div>
                  </div>

                  {/* Purely Helpful Candidate Actions — ZERO payment or referral buttons */}
                  <div className="flex shrink-0 flex-wrap items-center gap-2 lg:flex-col lg:items-end">
                    <button
                      type="button"
                      disabled={togglingAttendId === drive.id}
                      onClick={() => handleToggleAttend(drive.id)}
                      className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-semibold shadow-2xs transition disabled:opacity-60 ${
                        drive.user_attending
                          ? "border-emerald-600 bg-emerald-600 text-white hover:bg-emerald-700"
                          : "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                      }`}
                    >
                      <UserCheck className="h-3.5 w-3.5" />
                      I&apos;m Attending (
                      <span className="font-mono tabular-nums">
                        {drive.attendee_count ?? 0}
                      </span>
                      )
                    </button>

                    <button
                      type="button"
                      onClick={() => openDriveDetail(drive.id)}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700"
                    >
                      View Drive Pass &amp; Docs
                    </button>

                    <a
                      href={buildGoogleCalendarUrl(drive)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100"
                    >
                      <CalendarPlus className="h-3.5 w-3.5" />
                      Add to Calendar
                      <ExternalLink className="h-3 w-3 opacity-70" />
                    </a>

                    <button
                      type="button"
                      onClick={() => downloadDriveIcs(drive)}
                      title="Download .ics calendar file for Apple/Outlook"
                      className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
                    >
                      .ics
                    </button>

                    <a
                      href={buildMapsUrl(drive)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
                    >
                      Google Maps
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>

                    {drive.source_post_url && (
                      <a
                        href={drive.source_post_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-indigo-600 transition hover:bg-slate-50"
                      >
                        Original Post
                        <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    )}
                  </div>
                </div>
              </Card>
            ))}

            {data.total_pages > 1 && (
              <Card
                padding="sm"
                className="flex flex-col items-center justify-between gap-3 text-xs text-slate-600 sm:flex-row"
              >
                <div className="tabular-nums">
                  Page <span className="font-semibold text-slate-900">{data.page}</span> of{" "}
                  <span className="font-semibold text-slate-900">{data.total_pages}</span> ({data.total.toLocaleString()} drives)
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={data.page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                    Prev
                  </button>
                  <button
                    type="button"
                    disabled={data.page >= data.total_pages}
                    onClick={() => setPage((p) => Math.min(data.total_pages, p + 1))}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                  >
                    Next
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </Card>
            )}
          </div>
        )}
      </div>

      {/* Free Drive Pass Drawer */}
      <Modal
        open={Boolean(detailDrive || loadingDetail)}
        onClose={() => !loadingDetail && setDetailDrive(null)}
        variant="drawer"
        title={detailDrive?.title ?? "Loading Drive Details..."}
        subtitle={
          detailDrive
            ? `${detailDrive.company_name} • 100% Free Direct Walk-in`
            : undefined
        }
      >
        {loadingDetail ? (
          <div className="flex items-center justify-center py-16 text-slate-500">
            <Loader2 className="mr-2 h-5 w-5 animate-spin text-emerald-600" />
            Loading walk-in pass...
          </div>
        ) : detailDrive ? (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center gap-2">
              <CompanyLogo companyName={detailDrive.company_name} size="md" />
              <Badge variant="emerald">100% Free • Direct Walk-in</Badge>
              {detailDrive.experience_label && (
                <Badge variant="neutral" className="font-mono">
                  Exp: {detailDrive.experience_label}
                </Badge>
              )}
            </div>

            <WalkinDrivePass
              job={detailDrive}
              onToggleAttend={handleToggleAttend}
              togglingAttend={togglingAttendId === detailDrive.id}
            />

            {detailDrive.skills.length > 0 && (
              <div>
                <span className="text-xs font-bold text-slate-500 uppercase">
                  Key Skills
                </span>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {detailDrive.skills.map((skill) => (
                    <Badge key={skill} variant="indigo" className="rounded-md">
                      {skill}
                    </Badge>
                  ))}
                </div>
              </div>
            )}

            {detailDrive.description && (
              <div>
                <span className="text-xs font-bold text-slate-500 uppercase">
                  Drive Announcement Details
                </span>
                <p className="mt-1.5 whitespace-pre-line rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs leading-relaxed text-slate-700">
                  {detailDrive.description}
                </p>
              </div>
            )}
          </div>
        ) : null}
      </Modal>

      {/* Share a Walk-in Drive Community Modal */}
      <Modal
        open={shareOpen}
        onClose={() => !shareSubmitting && setShareOpen(false)}
        title="Share a Free Walk-in Drive"
        subtitle="Verified referrers & admins publish immediately; candidate submissions go through quick verification."
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleShareSubmit} className="space-y-4">
          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-0.5">
            <button
              type="button"
              onClick={() => setShareMode("paste")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                shareMode === "paste"
                  ? "bg-white text-slate-900 shadow-2xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Paste LinkedIn / HR Post
            </button>
            <button
              type="button"
              onClick={() => setShareMode("manual")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                shareMode === "manual"
                  ? "bg-white text-slate-900 shadow-2xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Enter Details Manually
            </button>
          </div>

          {shareError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800">
              {shareError}
            </div>
          )}

          {shareMode === "paste" ? (
            <div className="space-y-3">
              <div>
                <label className="text-xs font-bold text-slate-700">
                  Recruiter Post Text (Must include physical venue, Indian city &amp; upcoming date)
                </label>
                <textarea
                  required
                  rows={5}
                  value={shareRawText}
                  onChange={(e) => setShareRawText(e.target.value)}
                  placeholder={"Walk-In Drive at Infosys Bengaluru!\nRole: Java Microservices Developer (3-5 yrs)\nDate: This Saturday, 10 AM - 2 PM IST\nVenue: Electronics City Phase 1, Gate 2, Bengaluru"}
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-900 focus:border-emerald-500 focus:bg-white focus:outline-none"
                />
              </div>
              <div>
                <label className="text-xs font-bold text-slate-700">
                  Original LinkedIn / Portal URL (Optional)
                </label>
                <input
                  type="url"
                  value={shareSourceUrl}
                  onChange={(e) => setShareSourceUrl(e.target.value)}
                  placeholder="https://www.linkedin.com/posts/..."
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none"
                />
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-bold text-slate-700">Company</label>
                  <input
                    type="text"
                    required
                    value={shareCompany}
                    onChange={(e) => setShareCompany(e.target.value)}
                    placeholder="e.g., Razorpay"
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="text-xs font-bold text-slate-700">Domain</label>
                  <select
                    value={shareCategory}
                    onChange={(e) => setShareCategory(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                  >
                    {WALKIN_CATEGORIES.filter((c) => c !== "All Categories").map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <label className="text-xs font-bold text-slate-700">Role Title</label>
                <input
                  type="text"
                  required
                  value={shareTitle}
                  onChange={(e) => setShareTitle(e.target.value)}
                  placeholder="e.g., Senior QA Automation Engineer (Walk-in Drive)"
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-bold text-slate-700">Drive Date</label>
                  <input
                    type="date"
                    required
                    value={shareDate}
                    onChange={(e) => setShareDate(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="text-xs font-bold text-slate-700">Time Slot</label>
                  <input
                    type="text"
                    value={shareSlot}
                    onChange={(e) => setShareSlot(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-bold text-slate-700">City</label>
                  <select
                    value={shareCity}
                    onChange={(e) => setShareCity(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                  >
                    {WALKIN_CITIES.filter((c) => c !== "All Cities" && c !== "NCR").map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-xs font-bold text-slate-700">Experience (Optional)</label>
                  <input
                    type="text"
                    value={shareExp}
                    onChange={(e) => setShareExp(e.target.value)}
                    placeholder="e.g., 2-5 yrs"
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>
              <div>
                <label className="text-xs font-bold text-slate-700">Physical Office Venue</label>
                <textarea
                  required
                  rows={2}
                  value={shareVenue}
                  onChange={(e) => setShareVenue(e.target.value)}
                  placeholder="Full office park, building, street & landmark (Remote/Virtual drives are not accepted)"
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-bold text-slate-700">HR Contact / Ref (Optional)</label>
                  <input
                    type="text"
                    value={sharePoc}
                    onChange={(e) => setSharePoc(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="text-xs font-bold text-slate-700">Source URL (Optional)</label>
                  <input
                    type="url"
                    value={shareSourceUrl}
                    onChange={(e) => setShareSourceUrl(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
            <button
              type="button"
              disabled={shareSubmitting}
              onClick={() => setShareOpen(false)}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={shareSubmitting}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              {shareSubmitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Submit Free Walk-in Drive
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
