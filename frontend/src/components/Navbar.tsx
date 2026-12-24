import { useEffect, useRef, useState } from "react";
import {
  BadgeCheck,
  Bell,
  Calendar,
  ChevronDown,
  Compass,
  Database,
  Inbox,
  LogIn,
  LogOut,
  Send,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Sparkles,
  User,
  Wallet,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import type { UserNotificationItem } from "../types/job";
import { isNativeMobileApp } from "./ui";

export type AppRoute =
  | "/"
  | "/verified-jobs"
  | "/referrals/checkout"
  | "/walk-ins"
  | "/my-referrals"
  | "/profile"
  | "/referrer/verify"
  | "/referrer/inbox"
  | "/referrer/earnings"
  | "/admin"
  | "/admin/ingest"
  | "/admin/operations"
  | "/login"
  | "/register";

interface NavbarProps {
  route: AppRoute;
  onNavigate: (target: AppRoute) => void;
  onScrollHowItWorks: () => void;
  onOpenMobileAppModal?: () => void;
}

function MiniCompletionRing({ pct }: { pct: number }) {
  const r = 7;
  const c = 2 * Math.PI * r;
  const offset = c - (Math.min(100, Math.max(0, pct)) / 100) * c;
  return (
    <svg width="18" height="18" className="-rotate-90 shrink-0">
      <circle cx="9" cy="9" r={r} fill="none" stroke="#E2E8F0" strokeWidth="2.4" />
      <circle
        cx="9"
        cy="9"
        r={r}
        fill="none"
        stroke={pct >= 80 ? "#059669" : "#4F46E5"}
        strokeWidth="2.4"
        strokeDasharray={c}
        strokeDashoffset={offset}
        strokeLinecap="round"
      />
    </svg>
  );
}

export default function Navbar({
  route,
  onNavigate,
  onScrollHowItWorks,
  onOpenMobileAppModal,
}: NavbarProps) {
  const { user, authFetch, switchRoleMode, logout } = useAuth();
  const [activeRequestCount, setActiveRequestCount] = useState(0);
  const [openInboxCount, setOpenInboxCount] = useState(0);
  const [notifications, setNotifications] = useState<UserNotificationItem[]>([]);
  const [notifOpen, setNotifOpen] = useState(false);
  const [adminOpen, setAdminOpen] = useState(false);
  const adminRef = useRef<HTMLDivElement>(null);
  const notifRef = useRef<HTMLDivElement>(null);

  const isApprovedReferrer =
    user?.referrer_verification?.verification_status === "approved";
  const isAdmin = user?.is_admin === true;
  const profilePct = user?.candidate_profile?.completion_percentage ?? 0;

  // Determine active studio mode cleanly
  const isReferrerStudioRoute =
    route === "/referrer/inbox" ||
    route === "/referrer/earnings" ||
    (route === "/referrer/verify" && isApprovedReferrer);
  const studioMode: "candidate" | "referrer" =
    isApprovedReferrer && (user?.role_mode === "referrer" || isReferrerStudioRoute)
      ? "referrer"
      : "candidate";

  useEffect(() => {
    function handleOutside(e: MouseEvent) {
      if (adminRef.current && !adminRef.current.contains(e.target as Node)) {
        setAdminOpen(false);
      }
      if (notifRef.current && !notifRef.current.contains(e.target as Node)) {
        setNotifOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  useEffect(() => {
    if (!user) {
      setActiveRequestCount(0);
      setOpenInboxCount(0);
      return;
    }
    let active = true;
    async function loadCounts() {
      try {
        const res = await authFetch("/api/v1/referrals/my-requests");
        if (res.ok && active) {
          const items = (await res.json()) as { status: string }[];
          const cnt = items.filter((r) =>
            ["open_for_referrers", "claimed_in_progress", "referral_submitted"].includes(
              r.status
            )
          ).length;
          setActiveRequestCount(cnt);
        }
        const nRes = await authFetch("/api/v1/notifications");
        if (nRes.ok && active) {
          setNotifications((await nRes.json()) as UserNotificationItem[]);
        }
      } catch {
        // ignore count fetch error
      }
      if (isApprovedReferrer) {
        try {
          const res2 = await authFetch("/api/v1/referrals/referrer-inbox");
          if (res2.ok && active) {
            const inbox = (await res2.json()) as { status: string }[];
            setOpenInboxCount(
              inbox.filter((r) => r.status === "open_for_referrers").length
            );
          }
        } catch {
          // ignore inbox count fetch error
        }
      }
    }
    loadCounts();
    return () => {
      active = false;
    };
  }, [user, isApprovedReferrer, route, authFetch]);

  async function handleModeSwitch(mode: "candidate" | "referrer") {
    if (!user) {
      onNavigate("/login");
      return;
    }
    if (mode === "referrer") {
      if (!isApprovedReferrer) {
        onNavigate("/referrer/verify");
        return;
      }
      if (user.role_mode === "candidate") {
        await switchRoleMode("both").catch(() => {});
      } else if (user.role_mode !== "referrer" && user.role_mode !== "both") {
        await switchRoleMode("referrer").catch(() => {});
      }
      onNavigate("/referrer/inbox");
    } else {
      if (user.role_mode === "referrer") {
        await switchRoleMode("both").catch(() => {});
      }
      if (route === "/referrer/inbox" || route === "/referrer/verify") {
        onNavigate("/my-referrals");
      } else {
        onNavigate("/verified-jobs");
      }
    }
  }

  const navLinkClass = (active: boolean) =>
    `inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold transition sm:text-sm ${
      active
        ? "bg-slate-900 text-white shadow-xs"
        : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
    }`;

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur-md">
      <div className="mx-auto flex h-14 max-w-7xl flex-nowrap items-center justify-between gap-2 px-3.5 sm:h-16 sm:px-6 lg:px-8">
        {/* Brand + Primary Navigation */}
        <div className="flex min-w-0 items-center gap-5">
          <button
            type="button"
            onClick={() => onNavigate("/")}
            className="flex shrink-0 items-center gap-2 rounded-xl text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
          >
            <div className="relative flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-indigo-700 text-white shadow-xs sm:h-9 sm:w-9">
              <ShieldCheck className="h-4 w-4 sm:h-5 sm:w-5" />
              <span className="absolute -right-0.5 -bottom-0.5 h-2 w-2 rounded-full border-2 border-white bg-emerald-500 sm:h-2.5 sm:w-2.5" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <span className="font-heading text-sm font-extrabold tracking-tight text-slate-900 sm:text-base">
                  Refer<span className="text-indigo-600">Hub</span>
                </span>
                <span className="rounded-md border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[9px] font-bold text-emerald-700 sm:text-[10px]">
                  INDIA
                </span>
              </div>
              <p className="hidden text-[11px] font-medium text-slate-400 sm:block">
                Verified Referrals
              </p>
            </div>
          </button>

          <nav className="hidden flex-wrap items-center gap-1 md:flex" aria-label="Primary navigation">
            {/* Public / Logged-out Navigation */}
            {!user && (
              <>
                <a
                  href="/"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/");
                  }}
                  className={navLinkClass(route === "/")}
                >
                  Home
                </a>
                <a
                  href="/verified-jobs"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/verified-jobs");
                  }}
                  className={navLinkClass(route === "/verified-jobs")}
                >
                  <Compass className="h-4 w-4" />
                  Verified Jobs
                </a>
                <a
                  href="/walk-ins"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/walk-ins");
                  }}
                  className={navLinkClass(route === "/walk-ins")}
                >
                  <Calendar className="h-4 w-4 text-emerald-600" />
                  Walk-in Drives
                  <span className="rounded-full bg-emerald-100 px-1.5 py-0.5 text-[9px] font-extrabold text-emerald-800 uppercase">
                    FREE
                  </span>
                </a>
                <a
                  href="/#how-it-works"
                  onClick={(e) => {
                    e.preventDefault();
                    onScrollHowItWorks();
                  }}
                  className={navLinkClass(false)}
                >
                  How It Works
                </a>
              </>
            )}

            {/* Logged-in Candidate View */}
            {user && studioMode === "candidate" && (
              <>
                <a
                  href="/verified-jobs"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/verified-jobs");
                  }}
                  className={navLinkClass(route === "/verified-jobs")}
                >
                  <Compass className="h-4 w-4" />
                  Verified Jobs
                </a>
                <a
                  href="/walk-ins"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/walk-ins");
                  }}
                  className={navLinkClass(route === "/walk-ins")}
                >
                  <Calendar className="h-4 w-4 text-emerald-600" />
                  Walk-in Drives
                  <span className="rounded-full bg-emerald-100 px-1.5 py-0.5 text-[9px] font-extrabold text-emerald-800 uppercase">
                    FREE
                  </span>
                </a>
                <a
                  href="/my-referrals"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/my-referrals");
                  }}
                  className={navLinkClass(route === "/my-referrals")}
                >
                  <Send className="h-4 w-4" />
                  My Referrals
                  {activeRequestCount > 0 && (
                    <span className="rounded-full bg-indigo-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white tabular-nums">
                      {activeRequestCount}
                    </span>
                  )}
                </a>
                <a
                  href="/profile"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/profile");
                  }}
                  className={navLinkClass(route === "/profile")}
                >
                  <MiniCompletionRing pct={profilePct} />
                  My Profile
                  <span className="font-mono text-[11px] font-semibold tabular-nums opacity-80">
                    {profilePct}%
                  </span>
                </a>
                {!isApprovedReferrer && (
                  <a
                    href="/referrer/verify"
                    onClick={(e) => {
                      e.preventDefault();
                      onNavigate("/referrer/verify");
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold transition ${
                      route === "/referrer/verify"
                        ? "border-indigo-600 bg-indigo-600 text-white"
                        : "border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
                    }`}
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    Become a Referrer
                  </a>
                )}
              </>
            )}

            {/* Approved Referrer Studio View */}
            {user && studioMode === "referrer" && isApprovedReferrer && (
              <>
                <a
                  href="/referrer/inbox"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/referrer/inbox");
                  }}
                  className={navLinkClass(route === "/referrer/inbox")}
                >
                  <Inbox className="h-4 w-4" />
                  Referrer Inbox
                  {openInboxCount > 0 && (
                    <span className="rounded-full bg-emerald-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white tabular-nums">
                      {openInboxCount}
                    </span>
                  )}
                </a>
                <a
                  href="/referrer/earnings"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/referrer/earnings");
                  }}
                  className={navLinkClass(route === "/referrer/earnings")}
                >
                  <Wallet className="h-4 w-4" />
                  Earnings &amp; Payouts
                </a>
                <a
                  href="/referrer/verify"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("/referrer/verify");
                  }}
                  className={navLinkClass(route === "/referrer/verify")}
                >
                  <BadgeCheck className="h-4 w-4 text-emerald-600" />
                  Verification Badge
                </a>
              </>
            )}

            {/* Strict Admin Shield Link — ONLY visible when user?.is_admin === true */}
            {isAdmin && (
              <div className="relative flex items-center gap-1" ref={adminRef}>
                <a
                  href="/admin"
                  onClick={(e) => {
                    e.preventDefault();
                    setAdminOpen(false);
                    onNavigate("/admin");
                  }}
                  className={navLinkClass(route === "/admin")}
                >
                  <ShieldAlert className="h-4 w-4 text-indigo-600" />
                  Admin
                </a>
                <button
                  type="button"
                  aria-label="Admin legacy tools"
                  onClick={() => setAdminOpen((v) => !v)}
                  className="rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-100 hover:text-slate-800"
                >
                  <ChevronDown className="h-3.5 w-3.5" />
                </button>

                {adminOpen && (
                  <div className="absolute top-full left-0 mt-2 w-52 rounded-2xl border border-slate-200 bg-white p-1.5 shadow-xl">
                    <button
                      type="button"
                      onClick={() => {
                        setAdminOpen(false);
                        onNavigate("/admin");
                      }}
                      className={`flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs font-semibold transition ${
                        route === "/admin"
                          ? "bg-indigo-50 text-indigo-700"
                          : "text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <ShieldAlert className="h-4 w-4 text-indigo-600" />
                      Admin Control Center
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setAdminOpen(false);
                        onNavigate("/admin/operations");
                      }}
                      className={`mt-0.5 flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs font-semibold transition ${
                        route === "/admin/operations"
                          ? "bg-indigo-50 text-indigo-700"
                          : "text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <ShieldCheck className="h-4 w-4 text-indigo-600" />
                      Admin Operations
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setAdminOpen(false);
                        onNavigate("/admin/ingest");
                      }}
                      className={`mt-0.5 flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs font-semibold transition ${
                        route === "/admin/ingest"
                          ? "bg-indigo-50 text-indigo-700"
                          : "text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <Database className="h-4 w-4 text-indigo-600" />
                      Admin Sync
                    </button>
                  </div>
                )}
              </div>
            )}
          </nav>
        </div>

        {/* Right Controls (Single-row corner alignment) */}
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
          {!isNativeMobileApp() && onOpenMobileAppModal && (
            <button
              type="button"
              onClick={onOpenMobileAppModal}
              className="hidden items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-indigo-200 hover:bg-indigo-50/50 hover:text-indigo-700 md:inline-flex"
            >
              <Smartphone className="h-3.5 w-3.5 text-indigo-600" />
              Get App
            </button>
          )}
          {!user ? (
            <>
              <button
                type="button"
                onClick={() => onNavigate("/verified-jobs")}
                className={`inline-flex items-center gap-1 whitespace-nowrap rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition md:hidden ${
                  route === "/verified-jobs"
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                <Compass className="h-3.5 w-3.5" />
                Verified Jobs
              </button>
              <button
                type="button"
                onClick={() => onNavigate("/login")}
                className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700 md:border md:border-slate-200 md:bg-white md:px-3.5 md:py-2 md:text-sm md:text-slate-700 md:shadow-none md:hover:bg-slate-50"
              >
                <LogIn className="h-3.5 w-3.5 md:h-4 md:w-4" />
                Sign In
              </button>
              <button
                type="button"
                onClick={() => onNavigate("/register")}
                className="hidden items-center gap-1.5 whitespace-nowrap rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 md:inline-flex"
              >
                Get Referred
              </button>
            </>
          ) : (
            <>
              <div className="relative" ref={notifRef}>
                <button
                  type="button"
                  aria-label="Notifications"
                  onClick={() => setNotifOpen((v) => !v)}
                  className="relative inline-flex items-center justify-center rounded-xl border border-slate-200 bg-white p-2 text-slate-600 transition hover:bg-slate-50 hover:text-slate-900"
                >
                  <Bell className="h-4 w-4" />
                  {notifications.filter((n) => !n.is_read).length > 0 && (
                    <span className="absolute -top-1 -right-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-rose-600 px-1 font-mono text-[10px] font-bold text-white">
                      {notifications.filter((n) => !n.is_read).length}
                    </span>
                  )}
                </button>
                {notifOpen && (
                  <div className="absolute top-full right-0 z-50 mt-2 w-80 rounded-2xl border border-slate-200 bg-white p-2 shadow-xl">
                    <div className="border-b border-slate-100 px-2.5 py-1.5 text-xs font-bold text-slate-900">
                      Notifications
                    </div>
                    <div className="max-h-72 space-y-1 overflow-y-auto pt-1">
                      {notifications.length === 0 ? (
                        <div className="px-3 py-4 text-center text-xs text-slate-400">
                          No waitlist or referral notifications yet.
                        </div>
                      ) : (
                        notifications.map((n) => (
                          <button
                            key={n.id}
                            type="button"
                            onClick={async () => {
                              if (!n.is_read) {
                                await authFetch(`/api/v1/notifications/${n.id}/read`, {
                                  method: "POST",
                                }).catch(() => {});
                                setNotifications((prev) =>
                                  prev.map((x) => (x.id === n.id ? { ...x, is_read: true } : x))
                                );
                              }
                              setNotifOpen(false);
                              if (n.link_url) {
                                window.history.pushState(null, "", n.link_url);
                                onNavigate("/verified-jobs");
                              }
                            }}
                            className={`w-full rounded-xl p-2.5 text-left text-xs transition ${
                              n.is_read ? "bg-white hover:bg-slate-50" : "bg-indigo-50/70 hover:bg-indigo-50"
                            }`}
                          >
                            <div className="font-bold text-slate-900">{n.title}</div>
                            <div className="mt-0.5 text-[11px] text-slate-600">{n.message}</div>
                          </button>
                        ))
                      )}
                    </div>
                  </div>
                )}
              </div>
              <div
                className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-0.5"
                role="group"
                aria-label="Workspace mode switcher"
              >
                <button
                  type="button"
                  onClick={() => handleModeSwitch("candidate")}
                  className={`rounded-lg px-2 py-1 text-[11px] font-semibold transition sm:px-2.5 sm:text-xs ${
                    studioMode === "candidate" && route !== "/referrer/verify"
                      ? "bg-white text-slate-900 shadow-xs"
                      : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  <span className="sm:hidden">Candidate</span>
                  <span className="hidden sm:inline">Candidate View</span>
                </button>
                <button
                  type="button"
                  onClick={() => handleModeSwitch("referrer")}
                  className={`rounded-lg px-2 py-1 text-[11px] font-semibold transition sm:px-2.5 sm:text-xs ${
                    studioMode === "referrer" || route === "/referrer/verify"
                      ? "bg-indigo-600 text-white shadow-xs"
                      : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  <span className="sm:hidden">Referrer</span>
                  <span className="hidden sm:inline">Referrer Studio</span>
                </button>
              </div>

              <button
                type="button"
                onClick={() => onNavigate("/profile")}
                className="hidden items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs hover:bg-slate-100 xl:flex"
              >
                <User className="h-3.5 w-3.5 text-slate-500" />
                <span className="font-semibold text-slate-800">{user.full_name}</span>
                {isApprovedReferrer && (
                  <span className="inline-flex items-center gap-1 rounded-md bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800">
                    <BadgeCheck className="h-3 w-3" />
                    {user.referrer_verification?.company_name}
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => {
                  logout();
                  onNavigate("/");
                }}
                title="Sign out"
                className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2.5 py-2 text-xs font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Sign Out</span>
              </button>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
