import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import CustomJobRequestModal from "./components/CustomJobRequestModal";
import MobileBottomNav from "./components/MobileBottomNav";
import Navbar, { type AppRoute } from "./components/Navbar";
import ProtectedAdminRoute, { AdminRoute } from "./components/ProtectedAdminRoute";
import {
  AndroidLogo,
  AppleLogo,
  MobileAppDownloadModal,
  useMobileAppDownload,
} from "./components/ui";
import AuthPage from "./pages/AuthPages";
import LandingPage from "./pages/LandingPage";
import MyReferralsPage from "./pages/MyReferralsPage";
import ProfilePage from "./pages/ProfilePage";
import ReferralCheckoutPage from "./pages/ReferralCheckoutPage";
import ReferrerEarningsPage from "./pages/ReferrerEarningsPage";
import ReferrerInboxPage from "./pages/ReferrerInboxPage";
import ReferrerVerifyPage from "./pages/ReferrerVerifyPage";
import ResumeTailorPage from "./pages/ResumeTailorPage";
import VerifiedJobsPage from "./pages/VerifiedJobsPage";
import WalkInInterviewsPage from "./pages/WalkInInterviewsPage";

const AdminDashboardPage = lazy(() => import("./pages/AdminDashboardPage"));
const AdminOperationsPage = lazy(() => import("./pages/AdminOperationsPage"));
const AdminLoginPage = lazy(() => import("./pages/AdminLoginPage"));
const AdminSupportPage = lazy(() => import("./pages/AdminSupportPage"));
const CompanyPublicPage = lazy(() => import("./pages/CompanyPublicPage"));
const CustomLinkPage = lazy(() => import("./pages/CustomLinkPage"));
const IngestConsolePage = lazy(() => import("./pages/IngestConsolePage"));
const ResumeRoastPage = lazy(() => import("./pages/ResumeRoastPage"));
const SupportPage = lazy(() => import("./pages/SupportPage"));

function resolveRoute(pathname: string): AppRoute {
  if (pathname.startsWith("/admin/operations")) return "/admin/operations";
  if (pathname.startsWith("/admin/login")) return "/admin/login" as AppRoute;
  if (pathname.startsWith("/admin/ingest")) return "/admin/ingest";
  if (pathname === "/admin" || pathname.startsWith("/admin/")) return "/admin";
  if (pathname.startsWith("/referrals/checkout")) return "/referrals/checkout";
  if (pathname.startsWith("/walk-ins")) return "/walk-ins";
  if (pathname.startsWith("/verified-jobs")) return "/verified-jobs";
  if (pathname.startsWith("/my-referrals")) return "/my-referrals";
  if (pathname.startsWith("/profile")) return "/profile";
  if (pathname.startsWith("/referrer/earnings")) return "/referrer/earnings";
  if (pathname.startsWith("/referrer/inbox")) return "/referrer/inbox";
  if (pathname.startsWith("/referrer/verify") || pathname.startsWith("/join-referrer")) {
    return "/referrer/verify";
  }
  if (pathname.startsWith("/login")) return "/login";
  if (pathname.startsWith("/register")) return "/register";
  return "/";
}

export default function App() {
  const [route, setRoute] = useState<AppRoute>(() =>
    resolveRoute(window.location.pathname)
  );
  const [pathname, setPathname] = useState<string>(() => window.location.pathname);
  const [initialCompanyFilter, setInitialCompanyFilter] = useState<string | null>(
    null
  );
  const [globalCustomModalOpen, setGlobalCustomModalOpen] = useState(false);
  const appDl = useMobileAppDownload();

  useEffect(() => {
    const onPopState = () => {
      setPathname(window.location.pathname);
      setRoute(resolveRoute(window.location.pathname));
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = useCallback(
    (target: AppRoute | string, replace = false) => {
      const [pathOnly] = target.split("?");
      const nextPath = pathOnly || "/";
      const nextRoute = resolveRoute(nextPath);
      const currentFull = window.location.pathname + window.location.search;
      if (currentFull !== target) {
        if (replace) {
          window.history.replaceState(null, "", target);
        } else {
          window.history.pushState(null, "", target);
        }
        setPathname(nextPath);
        setRoute(nextRoute);
      } else if (route !== nextRoute || pathname !== nextPath) {
        setPathname(nextPath);
        setRoute(nextRoute);
      }
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
    [route, pathname]
  );

  const redirectToJobs = useCallback(() => {
    navigate("/verified-jobs", true);
  }, [navigate]);

  const scrollToHowItWorks = useCallback(() => {
    if (route !== "/" || pathname !== "/") {
      window.history.pushState(null, "", "/");
      setPathname("/");
      setRoute("/");
      window.setTimeout(() => {
        document
          .getElementById("how-it-works")
          ?.scrollIntoView({ behavior: "smooth" });
      }, 80);
    } else {
      document
        .getElementById("how-it-works")
        ?.scrollIntoView({ behavior: "smooth" });
    }
  }, [route]);

  const tailorMatch = pathname.match(/^\/jobs\/([^/]+)\/tailor-resume\/?$/);
  const companyPublicMatch = pathname.match(/^\/companies\/([^/]+)\/?$/);
  const isResumeRoast = pathname.startsWith("/resume-roast");
  const isSupportPage = pathname === "/support" || pathname.startsWith("/support/");
  const isAdminSupportPage = pathname.startsWith("/admin/support");
  const isCustomLinkPage = pathname.startsWith("/referrals/custom");
  const isCustomOverlayRoute = Boolean(
    tailorMatch ||
      companyPublicMatch ||
      isResumeRoast ||
      isSupportPage ||
      isAdminSupportPage ||
      isCustomLinkPage
  );

  return (
    <div className="min-h-screen bg-[#F8FAFC] pb-20 text-slate-900 md:pb-0">
      <Navbar
        route={route}
        onNavigate={(target) => navigate(target)}
        onScrollHowItWorks={scrollToHowItWorks}
        onOpenMobileAppModal={() => appDl.openModal("android")}
      />

      <main>
        {route === "/" && !isCustomOverlayRoute && (
          <LandingPage
            onExploreJobs={(company) => {
              if (company) setInitialCompanyFilter(company);
              navigate("/verified-jobs");
            }}
            onOpenJob={(job) =>
              navigate(`/verified-jobs?jobId=${encodeURIComponent(job.id)}`)
            }
            onRequestReferral={(job) =>
              navigate(
                `/referrals/checkout?orgName=${encodeURIComponent(job.company_name)}&externalJobId=${encodeURIComponent(job.external_job_id || String(job.id))}`
              )
            }
            onBecomeReferrer={() => navigate("/referrer/verify")}
            onOpenCustomJob={() => setGlobalCustomModalOpen(true)}
          />
        )}

        {route === "/referrals/checkout" && (
          <ReferralCheckoutPage
            onBackToJobs={() => navigate("/verified-jobs")}
            onNavigateToLogin={() => navigate("/login")}
            onNavigateToProfile={() => navigate("/profile")}
            onSuccessNavigate={() => navigate("/my-referrals")}
          />
        )}

        {route === "/verified-jobs" && (
          <VerifiedJobsPage
            initialCompanyFilter={initialCompanyFilter}
            onConsumeInitialCompany={() => setInitialCompanyFilter(null)}
            onNavigate={(path) => navigate(path)}
          />
        )}

        {route === "/walk-ins" && (
          <WalkInInterviewsPage onNavigateToLogin={() => navigate("/login")} />
        )}

        {route === "/my-referrals" && (
          <MyReferralsPage
            onNavigateToLogin={() => navigate("/login")}
            onNavigateToJobs={() => navigate("/verified-jobs")}
            onNavigateToProfile={() => navigate("/profile")}
          />
        )}

        {route === "/profile" && (
          <ProfilePage
            onNavigateToLogin={() => navigate("/login")}
            onNavigateToJobs={() => navigate("/verified-jobs")}
            onAccountDeleted={() => navigate("/")}
          />
        )}

        {route === "/referrer/verify" && (
          <ReferrerVerifyPage onNavigateToLogin={() => navigate("/login")} />
        )}

        {route === "/referrer/inbox" && (
          <ReferrerInboxPage
            onNavigateToLogin={() => navigate("/login")}
            onNavigateToVerify={() => navigate("/referrer/verify")}
            onNavigateToEarnings={() => navigate("/referrer/earnings")}
          />
        )}

        {route === "/referrer/earnings" && (
          <ReferrerEarningsPage
            onNavigateToLogin={() => navigate("/login")}
            onNavigateToVerify={() => navigate("/referrer/verify")}
          />
        )}

        {route === "/admin" && !isAdminSupportPage && (
          <AdminRoute onRedirect={redirectToJobs}>
            <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
              <AdminDashboardPage />
            </Suspense>
          </AdminRoute>
        )}

        {(route as string) === "/admin/login" && (
          <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
            <AdminLoginPage
              onSuccess={() => navigate("/admin/ingest")}
              onBackToJobs={() => navigate("/verified-jobs")}
            />
          </Suspense>
        )}

        {route === "/admin/operations" && (
          <ProtectedAdminRoute onRedirect={() => navigate("/admin/login" as AppRoute)}>
            <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
              <AdminOperationsPage
                onNavigateToLogin={() => navigate("/admin/login" as AppRoute)}
                onNavigateToIngest={() => navigate("/admin/ingest")}
              />
            </Suspense>
          </ProtectedAdminRoute>
        )}

        {route === "/admin/ingest" && (
          <ProtectedAdminRoute onRedirect={() => navigate("/admin/login" as AppRoute)}>
            <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
              <IngestConsolePage />
            </Suspense>
          </ProtectedAdminRoute>
        )}

        {tailorMatch && (
          <ResumeTailorPage
            jobId={tailorMatch[1]}
            onBack={() => navigate("/verified-jobs")}
            onAttachToCheckout={(jId, jrId, companyName, externalJobId) => {
              if (companyName && externalJobId) {
                navigate(
                  `/referrals/checkout?orgName=${encodeURIComponent(companyName)}&externalJobId=${encodeURIComponent(externalJobId)}&job_resume_id=${encodeURIComponent(jrId)}`
                );
              } else {
                navigate(
                  `/referrals/checkout?job_id=${encodeURIComponent(jId)}&job_resume_id=${encodeURIComponent(jrId)}`
                );
              }
            }}
          />
        )}

        {isAdminSupportPage && (
          <ProtectedAdminRoute onRedirect={() => navigate("/admin/login" as AppRoute)}>
            <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
              <AdminSupportPage />
            </Suspense>
          </ProtectedAdminRoute>
        )}

        {isResumeRoast && (
          <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
            <ResumeRoastPage onNavigate={(path) => navigate(path)} />
          </Suspense>
        )}

        {companyPublicMatch && (
          <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
            <CompanyPublicPage slug={companyPublicMatch[1]} onNavigate={(path) => navigate(path)} />
          </Suspense>
        )}

        {isCustomLinkPage && (
          <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
            <CustomLinkPage onNavigate={(path) => navigate(path)} />
          </Suspense>
        )}

        {isSupportPage && (
          <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading...</div>}>
            <SupportPage />
          </Suspense>
        )}

        {(route === "/login" || route === "/register") && !isCustomOverlayRoute && (
          <AuthPage
            mode={route === "/login" ? "login" : "register"}
            onNavigate={(path) => navigate(path)}
          />
        )}
      </main>

      <footer className="mt-16 border-t border-slate-200/80 bg-white py-6 text-center text-xs text-slate-500">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-3 px-4 sm:flex-row sm:px-6 lg:px-8">
          <div className="flex flex-col items-center gap-1 sm:flex-row sm:gap-3">
            <span className="font-heading font-bold text-slate-800">
              Refer<span className="text-indigo-600">Hub</span>
            </span>
            <span>
              Verified Employee Job Referrals in India • 24-Hour Escrow SLA
            </span>
            <button
              type="button"
              onClick={() => navigate("/resume-roast")}
              className="font-semibold text-indigo-600 hover:underline"
            >
              Free Resume Roast
            </button>
            <button
              type="button"
              onClick={() => navigate("/referrals/custom")}
              className="font-semibold text-slate-600 hover:text-indigo-600 hover:underline"
            >
              Paste Job Link
            </button>
            <button
              type="button"
              onClick={() => navigate("/support")}
              className="font-semibold text-slate-600 hover:text-indigo-600 hover:underline"
            >
              Support & FAQ
            </button>
          </div>
          {!appDl.isNative && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={appDl.handleAndroidClick}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-[11px] font-semibold text-slate-700 transition hover:border-emerald-300 hover:bg-emerald-50 hover:text-emerald-800"
              >
                <AndroidLogo className="h-3.5 w-3.5 text-emerald-600" />
                Android APK
              </button>
              <button
                type="button"
                onClick={appDl.handleIosClick}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-[11px] font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-900 hover:text-white"
              >
                <AppleLogo className="h-3.5 w-3.5" />
                iOS App
              </button>
            </div>
          )}
        </div>
      </footer>

      <MobileAppDownloadModal
        open={appDl.modalOpen}
        onClose={() => appDl.setModalOpen(false)}
        initialTab={appDl.initialTab}
        apkStatus={appDl.apkStatus}
      />

      <MobileBottomNav route={route} onNavigate={(target) => navigate(target)} />

      {globalCustomModalOpen && (
        <CustomJobRequestModal
          onClose={() => setGlobalCustomModalOpen(false)}
          onSuccessNavigate={() => {
            setGlobalCustomModalOpen(false);
            navigate("/my-referrals");
          }}
          onGoToProfile={() => {
            setGlobalCustomModalOpen(false);
            navigate("/profile");
          }}
          onGoToLogin={() => {
            setGlobalCustomModalOpen(false);
            navigate("/login");
          }}
        />
      )}
    </div>
  );
}
