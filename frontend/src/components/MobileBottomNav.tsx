import { useEffect, useState } from "react";
import { BadgeCheck, Calendar, Compass, Inbox, Send, User, Wallet } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import type { AppRoute } from "./Navbar";

interface MobileBottomNavProps {
  route: AppRoute;
  onNavigate: (target: AppRoute) => void;
}

export default function MobileBottomNav({
  route,
  onNavigate,
}: MobileBottomNavProps) {
  const { user, authFetch } = useAuth();
  const [activeRequestCount, setActiveRequestCount] = useState(0);
  const [openInboxCount, setOpenInboxCount] = useState(0);

  const isApprovedReferrer =
    user?.referrer_verification?.verification_status === "approved";
  const isReferrerStudioRoute =
    route === "/referrer/inbox" ||
    route === "/referrer/earnings" ||
    (route === "/referrer/verify" && isApprovedReferrer);
  const studioMode: "candidate" | "referrer" =
    isApprovedReferrer && (user?.role_mode === "referrer" || isReferrerStudioRoute)
      ? "referrer"
      : "candidate";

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
      } catch {
        // ignore count error
      }
      if (isApprovedReferrer) {
        try {
          const inboxRes = await authFetch("/api/v1/referrals/referrer-inbox");
          if (inboxRes.ok && active) {
            const items = (await inboxRes.json()) as { status: string }[];
            setOpenInboxCount(
              items.filter((r) => r.status === "open_for_referrers").length
            );
          }
        } catch {
          // ignore inbox count error
        }
      }
    }
    loadCounts();
    return () => {
      active = false;
    };
  }, [user?.id, route, isApprovedReferrer, authFetch]);

  const showReferrerTabs = isApprovedReferrer && studioMode === "referrer";

  const tabClass = (active: boolean) =>
    `relative flex flex-1 flex-col items-center justify-center gap-0.5 py-2 text-[11px] font-semibold transition ${
      active ? "text-indigo-600" : "text-slate-500 hover:text-slate-800"
    }`;

  return (
    <nav
      aria-label="Mobile bottom navigation"
      className="fixed inset-x-0 bottom-0 z-40 border-t border-slate-200/90 bg-white/95 backdrop-blur-md md:hidden"
      style={{ paddingBottom: "env(safe-area-inset-bottom, 0px)" }}
    >
      <div className="mx-auto flex max-w-md items-stretch justify-around px-2">
        {showReferrerTabs ? (
          <>
            <button
              type="button"
              onClick={() => onNavigate("/referrer/inbox")}
              className={tabClass(route === "/referrer/inbox")}
            >
              <div className="relative">
                <Inbox className="h-5 w-5" />
                {openInboxCount > 0 && (
                  <span className="absolute -top-1.5 -right-2.5 rounded-full bg-emerald-600 px-1.5 font-mono text-[9px] font-bold text-white tabular-nums">
                    {openInboxCount}
                  </span>
                )}
              </div>
              <span>Inbox</span>
            </button>

            <button
              type="button"
              onClick={() => onNavigate("/referrer/earnings")}
              className={tabClass(route === "/referrer/earnings")}
            >
              <Wallet className="h-5 w-5" />
              <span>Earnings</span>
            </button>

            <button
              type="button"
              onClick={() => onNavigate("/referrer/verify")}
              className={tabClass(route === "/referrer/verify")}
            >
              <BadgeCheck className="h-5 w-5" />
              <span>Badge</span>
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              onClick={() => onNavigate("/verified-jobs")}
              className={tabClass(route === "/verified-jobs" || route === "/")}
            >
              <Compass className="h-5 w-5" />
              <span>Jobs</span>
            </button>

            <button
              type="button"
              onClick={() => onNavigate("/walk-ins")}
              className={tabClass(route === "/walk-ins")}
            >
              <Calendar className="h-5 w-5" />
              <span>Walk-ins</span>
            </button>

            <button
              type="button"
              onClick={() => onNavigate("/my-referrals")}
              className={tabClass(route === "/my-referrals")}
            >
              <div className="relative">
                <Send className="h-5 w-5" />
                {activeRequestCount > 0 && (
                  <span className="absolute -top-1.5 -right-2.5 rounded-full bg-indigo-600 px-1.5 font-mono text-[9px] font-bold text-white tabular-nums">
                    {activeRequestCount}
                  </span>
                )}
              </div>
              <span>My Referrals</span>
            </button>

            <button
              type="button"
              onClick={() => onNavigate("/profile")}
              className={tabClass(route === "/profile")}
            >
              <User className="h-5 w-5" />
              <span>Profile</span>
            </button>
          </>
        )}
      </div>
    </nav>
  );
}
