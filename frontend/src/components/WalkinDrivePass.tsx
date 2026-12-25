import {
  Calendar,
  CalendarPlus,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  MapPin,
  UserCheck,
} from "lucide-react";
import type { JobCardOut } from "../types/job";

export function formatWalkinDateLabel(isoDate?: string | null): string {
  if (!isoDate) return "Upcoming Date";
  const dt = new Date(`${isoDate}T00:00:00`);
  if (Number.isNaN(dt.getTime())) return isoDate;
  return dt.toLocaleDateString("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function _nextDayCompact(dateCompact: string): string {
  const y = Number(dateCompact.slice(0, 4));
  const m = Number(dateCompact.slice(4, 6)) - 1;
  const d = Number(dateCompact.slice(6, 8));
  const dt = new Date(Date.UTC(y, m, d + 1));
  return `${dt.getUTCFullYear()}${String(dt.getUTCMonth() + 1).padStart(2, "0")}${String(dt.getUTCDate()).padStart(2, "0")}`;
}

function _parseTimeTo24h(raw: string): [number, number] | null {
  const m = raw.trim().match(/^(\d{1,2})(?::(\d{2}))?\s*(AM|PM)$/i);
  if (!m) return null;
  let hh = Number(m[1]);
  const mm = Number(m[2] || "0");
  const mer = m[3].toUpperCase();
  if (mer === "PM" && hh < 12) hh += 12;
  if (mer === "AM" && hh === 12) hh = 0;
  if (hh < 0 || hh > 23 || mm < 0 || mm > 59) return null;
  return [hh, mm];
}

function _buildCalendarDatesParam(job: JobCardOut): { start: string; end: string; isAllDay: boolean } {
  const datePart = (job.walkin_date || new Date().toISOString().slice(0, 10)).replace(/-/g, "");
  const slot = (job.walkin_time_slot || "").replace(/\bIST\b/gi, "").trim();
  const rangeMatch = slot.match(/(\d{1,2}(?::\d{2})?\s*(?:AM|PM))\s*(?:-|–|—|to)\s*(\d{1,2}(?::\d{2})?\s*(?:AM|PM))/i);
  if (rangeMatch) {
    const t1 = _parseTimeTo24h(rangeMatch[1]);
    const t2 = _parseTimeTo24h(rangeMatch[2]);
    if (t1 && t2) {
      const fmt = (hh: number, mm: number) =>
        `${datePart}T${String(hh).padStart(2, "0")}${String(mm).padStart(2, "0")}00`;
      const start = fmt(t1[0], t1[1]);
      const end = fmt(t2[0], t2[1]);
      if (end > start) return { start, end, isAllDay: false };
    }
  }
  return { start: datePart, end: _nextDayCompact(datePart), isAllDay: true };
}

export function buildGoogleCalendarUrl(job: JobCardOut): string {
  const { start, end } = _buildCalendarDatesParam(job);
  const title = `${job.company_name} Walk-in Interview: ${job.title}`;
  const location = [job.walkin_venue, job.walkin_city, "India"].filter(Boolean).join(", ");
  const docs = (job.walkin_documents_required || []).join("; ");
  const details = [
    `Role: ${job.title}`,
    job.walkin_time_slot ? `Reporting Window: ${job.walkin_time_slot}` : "",
    job.walkin_poc_details ? `POC / Reference: ${job.walkin_poc_details}` : "",
    docs ? `Documents Required: ${docs}` : "",
    job.apply_url ? `Details: ${job.apply_url}` : "",
  ]
    .filter(Boolean)
    .join("\n");

  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: title,
    dates: `${start}/${end}`,
    location,
    details,
    ctz: "Asia/Kolkata",
  });
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

export function downloadDriveIcs(job: JobCardOut) {
  const { start, end, isAllDay } = _buildCalendarDatesParam(job);
  const uid = `${job.id}@referhub.in`;
  const summary = `${job.company_name} Walk-in Interview: ${job.title}`.replace(/[\r\n]/g, " ");
  const location = (job.walkin_venue || job.walkin_city || "India").replace(/[\r\n]/g, ", ");
  const docs = (job.walkin_documents_required || []).join("; ");
  const description = [
    `Role: ${job.title}`,
    job.walkin_time_slot ? `Reporting Window: ${job.walkin_time_slot}` : "",
    job.walkin_poc_details ? `POC / Reference: ${job.walkin_poc_details}` : "",
    docs ? `Documents Required: ${docs}` : "",
    `Apply / Details: ${job.apply_url}`,
  ]
    .filter(Boolean)
    .join("\\n");

  const ics = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//ReferHub//Walk-in Drive Pass//EN",
    "BEGIN:VEVENT",
    `UID:${uid}`,
    isAllDay ? `DTSTART;VALUE=DATE:${start}` : `DTSTART;TZID=Asia/Kolkata:${start}`,
    isAllDay ? `DTEND;VALUE=DATE:${end}` : `DTEND;TZID=Asia/Kolkata:${end}`,
    `SUMMARY:${summary}`,
    `LOCATION:${location}`,
    `DESCRIPTION:${description}`,
    "END:VEVENT",
    "END:VCALENDAR",
  ].join("\r\n");

  const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${job.company_slug}-walkin-pass.ics`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export default function WalkinDrivePass({
  job,
  onToggleAttend,
  togglingAttend = false,
}: {
  job: JobCardOut;
  onToggleAttend?: (jobId: string) => void;
  togglingAttend?: boolean;
}) {
  const docs =
    job.walkin_documents_required && job.walkin_documents_required.length > 0
      ? job.walkin_documents_required
      : [
          "Updated Resume (2 hard copies)",
          "Government Photo ID (Aadhaar / PAN / Passport)",
        ];

  const mapsQuery = encodeURIComponent(
    [job.walkin_venue, job.walkin_city, "India"].filter(Boolean).join(", ")
  );
  const mapsUrl = `https://www.google.com/maps/search/?api=1&query=${mapsQuery}`;

  return (
    <div className="rounded-2xl border border-amber-200 bg-gradient-to-br from-amber-50/90 via-white to-emerald-50/60 p-4 shadow-2xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-200/70 pb-3">
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-full bg-amber-600 px-2.5 py-0.5 text-[11px] font-extrabold tracking-wide text-white uppercase">
            <Calendar className="h-3 w-3" />
            Walk-in Drive Pass
          </span>
          {job.walkin_city && (
            <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-bold text-emerald-800">
              {job.walkin_city}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {onToggleAttend && (
            <button
              type="button"
              disabled={togglingAttend}
              onClick={() => onToggleAttend(job.id)}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold shadow-2xs transition disabled:opacity-60 ${
                job.user_attending
                  ? "border-emerald-600 bg-emerald-600 text-white hover:bg-emerald-700"
                  : "border-emerald-200 bg-white text-emerald-700 hover:bg-emerald-50"
              }`}
            >
              <UserCheck className="h-3.5 w-3.5" />
              I&apos;m Attending (
              <span className="font-mono tabular-nums">{job.attendee_count ?? 0}</span>)
            </button>
          )}
          <a
            href={buildGoogleCalendarUrl(job)}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 shadow-2xs transition hover:bg-indigo-100"
          >
            <CalendarPlus className="h-3.5 w-3.5" />
            Add to Google Calendar
            <ExternalLink className="h-3 w-3 opacity-70" />
          </a>
          <button
            type="button"
            onClick={() => downloadDriveIcs(job)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-2xs transition hover:bg-slate-50"
          >
            <CalendarPlus className="h-3.5 w-3.5" />
            .ics
          </button>
        </div>
      </div>

      <div className="mt-3.5 space-y-3 text-xs text-slate-700">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200/80 bg-white px-3 py-2.5">
            <div className="flex items-center gap-1.5 text-[10px] font-bold tracking-wider text-slate-400 uppercase">
              <Calendar className="h-3 w-3 text-amber-600" />
              Drive Date
            </div>
            <p className="mt-1 font-mono text-xs font-bold text-slate-900">
              {formatWalkinDateLabel(job.walkin_date)}
            </p>
          </div>

          <div className="rounded-xl border border-slate-200/80 bg-white px-3 py-2.5">
            <div className="flex items-center gap-1.5 text-[10px] font-bold tracking-wider text-slate-400 uppercase">
              <Clock className="h-3 w-3 text-indigo-600" />
              Reporting Time Window
            </div>
            <p className="mt-1 font-mono text-xs font-bold text-slate-900">
              {job.walkin_time_slot || "Check drive details"}
            </p>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200/80 bg-white px-3 py-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-[10px] font-bold tracking-wider text-slate-400 uppercase">
              <MapPin className="h-3 w-3 text-rose-500" />
              Venue Address
            </span>
            <a
              href={mapsUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-600 hover:text-indigo-800 hover:underline"
            >
              Open in Google Maps
              <ExternalLink className="h-3 w-3" />
            </a>
          </div>
          <p className="mt-1 leading-relaxed font-medium text-slate-800">
            {job.walkin_venue || `${job.walkin_city || "India"} Office Venue`}
          </p>
        </div>

        {job.walkin_poc_details && (
          <div className="flex items-center gap-2 rounded-xl border border-emerald-200/80 bg-emerald-50/70 px-3 py-2 text-emerald-950">
            <UserCheck className="h-4 w-4 shrink-0 text-emerald-600" />
            <div>
              <span className="text-[10px] font-bold tracking-wider text-emerald-700 uppercase">
                HR Reference / POC Code:{" "}
              </span>
              <span className="font-mono font-bold">{job.walkin_poc_details}</span>
            </div>
          </div>
        )}

        <div className="rounded-xl border border-slate-200/80 bg-white px-3 py-2.5">
          <div className="flex items-center gap-1.5 text-[10px] font-bold tracking-wider text-slate-400 uppercase">
            <FileText className="h-3 w-3 text-slate-500" />
            Required Documents Checklist
          </div>
          <ul className="mt-2 space-y-1.5">
            {docs.map((doc) => (
              <li key={doc} className="flex items-start gap-2 text-xs text-slate-700">
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                <span>{doc}</span>
              </li>
            ))}
          </ul>
        </div>

        {job.source_post_url && (
          <a
            href={job.source_post_url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center justify-between rounded-xl border border-indigo-200 bg-indigo-50/70 px-3.5 py-2.5 text-xs font-semibold text-indigo-800 transition hover:bg-indigo-100"
          >
            <span>View Original Post</span>
            <ExternalLink className="h-3.5 w-3.5 shrink-0" />
          </a>
        )}
      </div>
    </div>
  );
}
