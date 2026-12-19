import { useState, type FormEvent } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  LogIn,
  ShieldCheck,
  Sparkles,
  UserPlus,
} from "lucide-react";
import { Card, useToast } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import type { RoleMode } from "../types/job";

interface AuthPageProps {
  mode: "login" | "register";
  onNavigate: (
    path:
      | "/verified-jobs"
      | "/profile"
      | "/referrer/verify"
      | "/referrer/inbox"
      | "/login"
      | "/register"
  ) => void;
}

export default function AuthPage({ mode, onNavigate }: AuthPageProps) {
  const { login, register, demoLogin } = useAuth();
  const { pushToast } = useToast();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [roleMode, setRoleMode] = useState<RoleMode>("candidate");
  const [submitting, setSubmitting] = useState(false);
  const [demoLoading, setDemoLoading] = useState<"candidate" | "referrer" | null>(
    null
  );
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    try {
      if (mode === "login") {
        const loggedIn = await login(email, password);
        pushToast({
          type: "success",
          title: `Welcome back, ${loggedIn.full_name}`,
        });
        onNavigate(
          loggedIn.referrer_verification?.verification_status === "approved" &&
            loggedIn.role_mode === "referrer"
            ? "/referrer/inbox"
            : "/verified-jobs"
        );
      } else {
        const created = await register({
          email,
          password,
          full_name: fullName,
          phone: phone || undefined,
          role_mode: roleMode,
        });
        pushToast({
          type: "success",
          title: "Account Created",
          description: `Signed in as ${created.full_name}`,
        });
        onNavigate(roleMode === "referrer" ? "/referrer/verify" : "/profile");
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDemoLogin(persona: "candidate" | "referrer") {
    setDemoLoading(persona);
    setErrorMsg(null);
    try {
      const u = await demoLogin(persona);
      pushToast({
        type: "success",
        title: `Signed in as ${u.full_name}`,
        description:
          persona === "referrer"
            ? "Approved Google Referrer Studio unlocked"
            : "85% Candidate Profile Ready",
      });
      onNavigate(persona === "referrer" ? "/referrer/inbox" : "/verified-jobs");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Demo login failed");
    } finally {
      setDemoLoading(null);
    }
  }

  function fillDemoCredentials() {
    setEmail("aarav.sharma@referhub-demo.in");
    setPassword("DemoPass123!");
    if (mode === "register") {
      setFullName("Aarav Sharma");
      setPhone("+91 9876543210");
    }
  }

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6 px-4 py-12 sm:px-6 lg:flex-row lg:items-start">
      <Card padding="lg" className="flex-1 p-7">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="font-heading text-2xl font-extrabold tracking-tight text-slate-950">
              {mode === "login"
                ? "Sign in to ReferHub"
                : "Create your ReferHub account"}
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              {mode === "login"
                ? "Access your verified referrals, profile, and referrer studio."
                : "Join as a candidate or verify your corporate email to refer talent."}
            </p>
          </div>
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
            {mode === "login" ? (
              <LogIn className="h-5 w-5" />
            ) : (
              <UserPlus className="h-5 w-5" />
            )}
          </div>
        </div>

        {errorMsg && (
          <div className="mt-4 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            <span>{errorMsg}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          {mode === "register" && (
            <>
              <div>
                <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                  Full Name
                </label>
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="e.g. Aarav Sharma"
                  className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    Phone (Optional)
                  </label>
                  <input
                    type="text"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="+91 9876543210"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
                    I want to
                  </label>
                  <select
                    value={roleMode}
                    onChange={(e) => setRoleMode(e.target.value as RoleMode)}
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
                  >
                    <option value="candidate">Find Referrals (Candidate)</option>
                    <option value="referrer">Give Referrals (Referrer)</option>
                    <option value="both">Both Candidate &amp; Referrer</option>
                  </select>
                </div>
              </div>
            </>
          )}

          <div>
            <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
              Email Address
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-bold tracking-wider text-slate-600 uppercase">
              Password
            </label>
            <input
              type="password"
              required
              minLength={6}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 6 characters"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none"
            />
          </div>

          {mode === "login" && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={fillDemoCredentials}
                className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 hover:underline"
              >
                Fill Demo Credentials
              </button>
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-60"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                {mode === "login" ? "Signing in..." : "Creating account..."}
              </>
            ) : mode === "login" ? (
              "Sign In"
            ) : (
              "Create Account"
            )}
          </button>
        </form>

        <div className="mt-6 border-t border-slate-100 pt-4 text-center text-sm text-slate-500">
          {mode === "login" ? (
            <>
              New to ReferHub?{" "}
              <button
                type="button"
                onClick={() => onNavigate("/register")}
                className="font-semibold text-indigo-600 hover:underline"
              >
                Create an account
              </button>
            </>
          ) : (
            <>
              Already registered?{" "}
              <button
                type="button"
                onClick={() => onNavigate("/login")}
                className="font-semibold text-indigo-600 hover:underline"
              >
                Sign in
              </button>
            </>
          )}
        </div>
      </Card>

      {/* Quick Demo Box */}
      <aside className="w-full space-y-4 rounded-2xl border border-indigo-200 bg-indigo-50/60 p-6 lg:w-80">
        <div className="flex items-center gap-2 text-sm font-bold text-indigo-950">
          <Sparkles className="h-4 w-4 text-indigo-600" />
          One-Click Demo Accounts
        </div>
        <p className="text-xs leading-relaxed text-indigo-900/80">
          Explore the complete two-sided marketplace immediately without manual setup.
        </p>

        <div className="space-y-3 pt-1">
          <button
            type="button"
            disabled={demoLoading !== null}
            onClick={() => handleDemoLogin("candidate")}
            className="flex w-full items-start gap-3 rounded-xl border border-indigo-200 bg-white p-3.5 text-left shadow-xs transition hover:border-indigo-400 hover:shadow-sm disabled:opacity-60"
          >
            {demoLoading === "candidate" ? (
              <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-indigo-600" />
            ) : (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
            )}
            <div>
              <div className="text-sm font-bold text-slate-900">
                Demo Candidate (Aarav)
              </div>
              <div className="mt-0.5 text-xs text-slate-500">
                4.5 yrs Backend • 85% Ready • Can request referrals
              </div>
            </div>
          </button>

          <button
            type="button"
            disabled={demoLoading !== null}
            onClick={() => handleDemoLogin("referrer")}
            className="flex w-full items-start gap-3 rounded-xl border border-indigo-200 bg-white p-3.5 text-left shadow-xs transition hover:border-indigo-400 hover:shadow-sm disabled:opacity-60"
          >
            {demoLoading === "referrer" ? (
              <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-indigo-600" />
            ) : (
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-indigo-600" />
            )}
            <div>
              <div className="text-sm font-bold text-slate-900">
                Demo Referrer (Priya)
              </div>
              <div className="mt-0.5 text-xs text-slate-500">
                Approved @google.com • Referrer Studio + Admin
              </div>
            </div>
          </button>
        </div>
      </aside>
    </div>
  );
}
