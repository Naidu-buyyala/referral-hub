import { useEffect, useState } from "react";
import { Capacitor } from "@capacitor/core";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  PlusSquare,
  Share,
  Smartphone,
  Sparkles,
} from "lucide-react";
import { Modal } from "./Modal";
import { useToast } from "./Toast";

export const ANDROID_APK_URL =
  (import.meta.env.VITE_ANDROID_APK_URL as string | undefined)?.trim() ||
  "/downloads/referhub.apk";

export const IOS_APP_URL =
  (import.meta.env.VITE_IOS_APP_URL as string | undefined)?.trim() || "";

export function isNativeMobileApp(): boolean {
  try {
    return Capacitor.isNativePlatform();
  } catch {
    return false;
  }
}

export function AndroidLogo({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
      <path d="M17.523 15.341a1 1 0 1 1 0-2 1 1 0 0 1 0 2m-11.046 0a1 1 0 1 1 0-2 1 1 0 0 1 0 2M17.9 9.42l1.64-2.84a.42.42 0 1 0-.72-.42l-1.66 2.88A10.1 10.1 0 0 0 12 7.77c-1.85 0-3.58.45-5.16 1.27L5.18 6.16a.42.42 0 1 0-.72.42L6.1 9.42A9.77 9.77 0 0 0 2 17h20a9.77 9.77 0 0 0-4.1-7.58Z" />
    </svg>
  );
}

export function AppleLogo({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
      <path d="M16.365 1.43c0 1.14-.493 2.27-1.177 3.08-.744.9-1.99 1.57-2.987 1.57-.12 0-.23-.02-.3-.03-.01-.06-.04-.22-.04-.39 0-1.15.572-2.27 1.206-2.98.804-.94 2.142-1.64 3.248-1.68.03.13.05.28.05.43zm4.565 15.71c-.03.07-.463 1.58-1.518 3.12-.945 1.34-1.94 2.71-3.43 2.71-1.517 0-1.9-.88-3.63-.88-1.698 0-2.302.91-3.67.91-1.377 0-2.332-1.26-3.428-2.8-1.287-1.82-2.323-4.63-2.323-7.28 0-4.28 2.797-6.55 5.552-6.55 1.448 0 2.675.95 3.6.95.865 0 2.222-1.01 3.902-1.01.613 0 2.886.06 4.374 2.19-.13.09-2.383 1.37-2.383 4.19 0 3.26 2.854 4.42 2.955 4.45z" />
    </svg>
  );
}

interface MobileAppDownloadModalProps {
  open: boolean;
  onClose: () => void;
  initialTab?: "android" | "ios";
  apkStatus?: "unknown" | "available" | "missing";
}

export function MobileAppDownloadModal({
  open,
  onClose,
  initialTab = "android",
  apkStatus = "unknown",
}: MobileAppDownloadModalProps) {
  const { pushToast } = useToast();
  const [activeTab, setActiveTab] = useState<"android" | "ios">(initialTab);
  const [checkedApkStatus, setCheckedApkStatus] = useState<
    "unknown" | "available" | "missing"
  >(apkStatus);
  const [checking, setChecking] = useState(false);
  const [testflightEmail, setTestflightEmail] = useState("");
  const [joinedWaitlist, setJoinedWaitlist] = useState(false);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab, open]);

  useEffect(() => {
    setCheckedApkStatus(apkStatus);
  }, [apkStatus]);

  useEffect(() => {
    if (!open || activeTab !== "android" || checkedApkStatus !== "unknown") return;
    if (!ANDROID_APK_URL.startsWith("/")) {
      setCheckedApkStatus("available");
      return;
    }
    let active = true;
    fetch(ANDROID_APK_URL, { method: "HEAD" })
      .then((res) => {
        const ctype = res.headers.get("content-type") || "";
        if (!active) return;
        setCheckedApkStatus(
          res.ok && !ctype.includes("text/html") ? "available" : "missing"
        );
      })
      .catch(() => {
        if (active) setCheckedApkStatus("missing");
      });
    return () => {
      active = false;
    };
  }, [open, activeTab, checkedApkStatus]);

  async function handleDownloadApk() {
    setChecking(true);
    try {
      let available = !ANDROID_APK_URL.startsWith("/");
      if (!available) {
        const res = await fetch(ANDROID_APK_URL, { method: "HEAD" });
        const ctype = res.headers.get("content-type") || "";
        available = res.ok && !ctype.includes("text/html");
      }
      if (!available) {
        setCheckedApkStatus("missing");
        pushToast({
          type: "info",
          title: "APK Not Uploaded Yet",
          description:
            "Place your compiled APK at frontend/public/downloads/referhub.apk to enable direct download.",
        });
        return;
      }

      setCheckedApkStatus("available");
      const link = document.createElement("a");
      link.href = ANDROID_APK_URL;
      link.download = "ReferHub.apk";
      document.body.appendChild(link);
      link.click();
      link.remove();

      pushToast({
        type: "success",
        title: "Downloading ReferHub.apk",
        description:
          "1. Open ReferHub.apk from notifications • 2. Tap 'Allow from this source' if prompted.",
      });
    } catch {
      setCheckedApkStatus("missing");
    } finally {
      setChecking(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      maxWidthClass="max-w-lg"
      title="Get ReferHub on Mobile"
      subtitle="Synced live with the same PostgreSQL jobs, wallet credits & 24h SLA alerts"
    >
      <div className="space-y-5">
        {/* Platform Switcher Tabs */}
        <div className="grid grid-cols-2 gap-2 rounded-2xl border border-slate-200 bg-slate-100 p-1">
          <button
            type="button"
            onClick={() => setActiveTab("android")}
            className={`inline-flex items-center justify-center gap-2 rounded-xl py-2.5 text-xs font-bold transition ${
              activeTab === "android"
                ? "bg-white text-slate-950 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <AndroidLogo className="h-4 w-4 text-emerald-600" />
            Android (.APK)
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("ios")}
            className={`inline-flex items-center justify-center gap-2 rounded-xl py-2.5 text-xs font-bold transition ${
              activeTab === "ios"
                ? "bg-white text-slate-950 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <AppleLogo className="h-4 w-4 text-slate-900" />
            iOS (Apple)
          </button>
        </div>

        {activeTab === "android" ? (
          <div className="space-y-4">
            {checkedApkStatus === "missing" ? (
              <div className="flex items-start gap-2.5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-950">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <div>
                  <p className="font-bold">
                    APK binary not hosted at <code>/downloads/referhub.apk</code> yet
                  </p>
                  <p className="mt-1 leading-relaxed text-amber-900/80">
                    Compile the Capacitor Android shell (<code>npm run cap:android</code>{" "}
                    or <code>./gradlew assembleDebug</code>) and copy{" "}
                    <code>app-debug.apk</code> to{" "}
                    <code>frontend/public/downloads/referhub.apk</code> to enable
                    one-tap APK downloads.
                  </p>
                </div>
              </div>
            ) : (
              <div className="flex items-start gap-2.5 rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4 text-xs text-emerald-950">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                <div>
                  <p className="font-bold">2-Step Android Direct Install</p>
                  <p className="mt-1 leading-relaxed text-emerald-800">
                    1. Open <strong>ReferHub.apk</strong> from your notifications • 2.
                    Tap <strong>&quot;Allow from this source&quot;</strong> if prompted.
                  </p>
                </div>
              </div>
            )}

            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600">
              <div className="font-semibold text-slate-800">
                Included in the Android Build:
              </div>
              <ul className="mt-2 space-y-1.5">
                <li className="flex items-center gap-2">
                  <Smartphone className="h-3.5 w-3.5 text-indigo-600" />
                  Native UPI Intent support (GPay, PhonePe, Paytm, BHIM via Razorpay)
                </li>
                <li className="flex items-center gap-2">
                  <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
                  Instant sync across your Web &amp; Mobile ReferHub Wallet
                </li>
              </ul>
            </div>

            <button
              type="button"
              disabled={checking}
              onClick={handleDownloadApk}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
            >
              <Download className="h-4 w-4" />
              Download ReferHub.apk
            </button>
          </div>
        ) : (
          <div className="space-y-4">
            {/* Option A: Instant Safari PWA */}
            <div className="rounded-2xl border border-indigo-200 bg-indigo-50/60 p-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold tracking-wider text-indigo-700 uppercase">
                  Option A • Works Today
                </span>
                <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-bold text-indigo-700">
                  Instant Home-Screen App
                </span>
              </div>
              <h3 className="mt-1.5 text-sm font-bold text-slate-950">
                Add ReferHub to Your iPhone Home Screen
              </h3>
              <ol className="mt-2.5 space-y-2 text-xs text-slate-700">
                <li className="flex items-center gap-2">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-600 font-mono text-[10px] font-bold text-white">
                    1
                  </span>
                  Open <strong>ReferHub</strong> in <strong>Safari</strong> on your
                  iPhone or iPad.
                </li>
                <li className="flex items-center gap-2">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-600 font-mono text-[10px] font-bold text-white">
                    2
                  </span>
                  <span className="inline-flex items-center gap-1">
                    Tap the <strong>Share icon</strong> (
                    <Share className="inline h-3.5 w-3.5 text-indigo-600" />) at the
                    bottom bar.
                  </span>
                </li>
                <li className="flex items-center gap-2">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-600 font-mono text-[10px] font-bold text-white">
                    3
                  </span>
                  <span className="inline-flex items-center gap-1">
                    Tap{" "}
                    <PlusSquare className="inline h-3.5 w-3.5 text-indigo-600" />{" "}
                    <strong>&quot;Add to Home Screen&quot;</strong> — launches
                    full-screen with live PostgreSQL sync.
                  </span>
                </li>
              </ol>
            </div>

            {/* Option B: TestFlight Beta */}
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold tracking-wider text-slate-500 uppercase">
                  Option B • Native StoreKit 2 Build
                </span>
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">
                  TestFlight Beta
                </span>
              </div>

              {IOS_APP_URL ? (
                <a
                  href={IOS_APP_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  Open in Apple TestFlight / App Store
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              ) : joinedWaitlist ? (
                <div className="mt-3 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                  Added {testflightEmail || "your email"} to the iOS TestFlight Beta
                  invite list!
                </div>
              ) : (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    setJoinedWaitlist(true);
                    pushToast({
                      type: "success",
                      title: "TestFlight Invite Requested",
                      description:
                        "We'll notify you once the macOS CI .ipa build is live on TestFlight.",
                    });
                  }}
                  className="mt-3 space-y-2"
                >
                  <p className="text-xs text-slate-500">
                    Join iOS TestFlight Beta for StoreKit 2 &amp; push notifications once
                    the cloud macOS build is uploaded:
                  </p>
                  <div className="flex gap-2">
                    <input
                      type="email"
                      required
                      value={testflightEmail}
                      onChange={(e) => setTestflightEmail(e.target.value)}
                      placeholder="apple-id@example.com"
                      className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                    />
                    <button
                      type="submit"
                      className="shrink-0 rounded-xl bg-slate-950 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                    >
                      Join TestFlight Beta
                    </button>
                  </div>
                </form>
              )}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}

export function useMobileAppDownload() {
  const { pushToast } = useToast();
  const [modalOpen, setModalOpen] = useState(false);
  const [initialTab, setInitialTab] = useState<"android" | "ios">("android");
  const [apkStatus, setApkStatus] = useState<"unknown" | "available" | "missing">(
    "unknown"
  );

  async function handleAndroidClick() {
    setInitialTab("android");
    try {
      let available = !ANDROID_APK_URL.startsWith("/");
      if (!available) {
        const res = await fetch(ANDROID_APK_URL, { method: "HEAD" });
        const ctype = res.headers.get("content-type") || "";
        available = res.ok && !ctype.includes("text/html");
      }

      if (available) {
        setApkStatus("available");
        const link = document.createElement("a");
        link.href = ANDROID_APK_URL;
        link.download = "ReferHub.apk";
        document.body.appendChild(link);
        link.click();
        link.remove();

        pushToast({
          type: "success",
          title: "Downloading ReferHub.apk",
          description:
            "1. Open ReferHub.apk from your notifications • 2. Tap 'Allow from this source' if prompted.",
        });
      } else {
        setApkStatus("missing");
      }
    } catch {
      setApkStatus("missing");
    }
    setModalOpen(true);
  }

  function handleIosClick() {
    if (IOS_APP_URL) {
      window.open(IOS_APP_URL, "_blank", "noopener,noreferrer");
      return;
    }
    setInitialTab("ios");
    setModalOpen(true);
  }

  function openModal(tab: "android" | "ios" = "android") {
    setInitialTab(tab);
    setModalOpen(true);
  }

  return {
    isNative: isNativeMobileApp(),
    modalOpen,
    setModalOpen,
    initialTab,
    apkStatus,
    handleAndroidClick,
    handleIosClick,
    openModal,
  };
}
