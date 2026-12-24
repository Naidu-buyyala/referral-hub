import { useState, type FormEvent } from "react";
import { Loader2, Lock, ShieldCheck } from "lucide-react";
import { Card } from "../components/ui";
import { useAuth } from "../context/AuthContext";

interface AdminLoginPageProps {
  onSuccess: () => void;
  onBackToJobs: () => void;
}

export default function AdminLoginPage({ onSuccess, onBackToJobs }: AdminLoginPageProps) {
  const { login, logout, user } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      // Verify admin role immediately after login
      const token = localStorage.getItem("referhub_access_token") || localStorage.getItem("access_token");
      const meRes = await fetch("/api/v1/auth/me", {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      const me = meRes.ok ? await meRes.json() : null;
      if (!me?.is_admin) {
        logout();
        setError("403 Unauthorized: This login is restricted to standalone Admin accounts.");
        return;
      }
      onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid admin credentials.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto flex max-w-md flex-col justify-center px-4 py-14">
      <Card padding="lg" className="space-y-5 border-slate-300 shadow-md">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-900 text-white">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h1 className="font-heading text-lg font-extrabold text-slate-950">
              Admin Console Login
            </h1>
            <p className="text-xs text-slate-500">
              Strictly isolated from candidate &amp; referrer accounts.
            </p>
          </div>
        </div>

        {user && !user.is_admin && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            You are currently signed in as a normal user (<strong>{user.email}</strong>).
            Sign in with a standalone Admin account to continue.
          </div>
        )}

        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs font-medium text-rose-800">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              Admin Email
            </label>
            <input
              type="email"
              required
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="admin@referhub.in"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              Password
            </label>
            <input
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-bold text-white transition hover:bg-slate-800 disabled:opacity-60"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Lock className="h-4 w-4" />}
            Sign In to Admin Console
          </button>
        </form>

        <button
          type="button"
          onClick={onBackToJobs}
          className="w-full text-center text-xs font-semibold text-slate-500 hover:text-slate-800"
        >
          ← Back to Verified Jobs
        </button>
      </Card>
    </div>
  );
}
