import { useCallback, useEffect, useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  HelpCircle,
  Loader2,
  MessageSquarePlus,
  Search,
  Send,
  Ticket,
} from "lucide-react";
import { apiUrl } from "../services/apiBase";
import { Badge, Card, useToast } from "../components/ui";
import { useAuth } from "../context/AuthContext";

interface SupportTicketItem {
  id: string;
  email: string;
  category: string;
  referral_request_id: string | null;
  subject: string;
  message: string;
  status: "open" | "in_progress" | "resolved";
  admin_reply: string | null;
  created_at: string | null;
}

const FAQS = [
  {
    q: "How does the 24-hour escrow refund SLA work?",
    a: "When you request a referral, your ₹99 / ₹149 / ₹199 fee is held in escrow — never sent directly to individuals. If no verified employee claims your request and uploads timestamped ATS proof within 24 hours, 100% is auto-refunded via Razorpay or credited to your ReferHub wallet.",
  },
  {
    q: "Does the ₹49 30-Day Job Hunt Pass auto-renew?",
    a: "Never. It is a one-time UPI / Razorpay payment for 30 full days with auto_renew turned off. You also earn +30 free days every time a friend you invite completes their first paid referral request.",
  },
  {
    q: "What if Razorpay deducted money but my request didn't show up?",
    a: "Open a ticket below under 'Payment Issue' with your order/payment ID. We verify and reconcile Razorpay webhooks within a few business hours.",
  },
  {
    q: "Why did my resume get a low ATS score?",
    a: "ReferHub uses strict required-skill-overlap caps so we never inflate scores with fake confidence. Missing must-have skills, 2-column PDFs, scanned images, or missing metrics lower your honest score. Use our Tailor Resume tool to add verified, green-highlighted fixes.",
  },
  {
    q: "How are referrers verified and paid?",
    a: "Referrers verify ownership of their official corporate email via OTP. Payouts (₹70 / ₹110 / ₹150 depending on company tier) are only released after valid timestamped ATS referral proof is submitted.",
  },
  {
    q: "What is the duplicate-application rule?",
    a: "Most companies void employee referral bonuses if a candidate applied directly to the exact same requisition ID within the past 6 months. Always confirm you haven't already applied directly before requesting a referral.",
  },
];

export default function SupportPage() {
  const { user, authFetch } = useAuth();
  const { pushToast } = useToast();
  const [tab, setTab] = useState<"faq" | "new" | "mine">("faq");
  const [search, setSearch] = useState("");
  const [openIdx, setOpenIdx] = useState<number | null>(0);

  const [email, setEmail] = useState(user?.email || "");
  const [category, setCategory] = useState("referral_refund");
  const [refId, setRefId] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const [tickets, setTickets] = useState<SupportTicketItem[]>([]);
  const [loadingTickets, setLoadingTickets] = useState(false);

  useEffect(() => {
    if (user?.email) setEmail(user.email);
  }, [user?.email]);

  const loadMyTickets = useCallback(async () => {
    if (!user) return;
    setLoadingTickets(true);
    try {
      const res = await authFetch("/api/v1/support/my-tickets");
      if (res.ok) setTickets(await res.json());
    } finally {
      setLoadingTickets(false);
    }
  }, [user, authFetch]);

  useEffect(() => {
    if (tab === "mine" && user) loadMyTickets();
  }, [tab, user, loadMyTickets]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    try {
      const fetcher = user ? authFetch : fetch;
      const endpoint = user ? "/api/v1/support/tickets" : apiUrl("/api/v1/support/tickets");
      const res = await fetcher(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: user?.email || email,
          category,
          referral_request_id: refId.trim() || null,
          subject,
          message,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || "Could not submit ticket.");
      pushToast({ type: "success", title: "Ticket submitted", description: "Our support team will reply soon." });
      setSubject("");
      setMessage("");
      setRefId("");
      if (user) {
        setTab("mine");
        loadMyTickets();
      }
    } catch (err) {
      pushToast({ type: "error", title: "Error", description: err instanceof Error ? err.message : "Failed" });
    } finally {
      setSubmitting(false);
    }
  }

  const filteredFaqs = FAQS.filter(
    (f) =>
      !search.trim() ||
      f.q.toLowerCase().includes(search.toLowerCase()) ||
      f.a.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="mx-auto max-w-4xl px-4 py-10">
      <div className="mb-6">
        <Badge variant="indigo">Help Center & Support</Badge>
        <h1 className="mt-2 text-3xl font-bold text-slate-900">How can we help?</h1>
        <p className="mt-1 text-sm text-slate-600">
          Search escrow refund rules, ₹49 Pass FAQs, or raise a support ticket directly.
        </p>
      </div>

      <div className="mb-6 flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setTab("faq")}
          className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold ${
            tab === "faq" ? "bg-indigo-600 text-white" : "bg-white text-slate-700 border border-slate-200"
          }`}
        >
          <HelpCircle className="h-3.5 w-3.5" /> FAQs
        </button>
        <button
          type="button"
          onClick={() => setTab("new")}
          className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold ${
            tab === "new" ? "bg-indigo-600 text-white" : "bg-white text-slate-700 border border-slate-200"
          }`}
        >
          <MessageSquarePlus className="h-3.5 w-3.5" /> Raise a Ticket
        </button>
        {user && (
          <button
            type="button"
            onClick={() => setTab("mine")}
            className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold ${
              tab === "mine" ? "bg-indigo-600 text-white" : "bg-white text-slate-700 border border-slate-200"
            }`}
          >
            <Ticket className="h-3.5 w-3.5" /> My Tickets
          </button>
        )}
      </div>

      {tab === "faq" && (
        <div className="space-y-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search refunds, Razorpay, auto-renew, ATS score..."
              className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
          {filteredFaqs.map((faq, idx) => (
            <Card key={idx} className="overflow-hidden">
              <button
                type="button"
                onClick={() => setOpenIdx(openIdx === idx ? null : idx)}
                className="flex w-full items-center justify-between px-5 py-4 text-left text-sm font-semibold text-slate-900"
              >
                <span>{faq.q}</span>
                {openIdx === idx ? <ChevronUp className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
              </button>
              {openIdx === idx && (
                <div className="border-t border-slate-100 bg-slate-50 px-5 py-3 text-sm text-slate-600">
                  {faq.a}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}

      {tab === "new" && (
        <Card className="p-6">
          <form onSubmit={handleSubmit} className="space-y-4">
            {!user && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Your Email</label>
                <input
                  required
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                  placeholder="you@example.com"
                />
              </div>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Category</label>
                <select
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                >
                  <option value="referral_refund">Referral Refund / Escrow</option>
                  <option value="payment_issue">Payment / Razorpay Issue</option>
                  <option value="resume_ats">Resume / ATS Score</option>
                  <option value="account">Account & Verification</option>
                  <option value="bug_report">Bug Report</option>
                  <option value="other">Other</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Referral Request ID (Optional)
                </label>
                <input
                  type="text"
                  value={refId}
                  onChange={(e) => setRefId(e.target.value)}
                  placeholder="Paste UUID if related to a referral"
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">Subject</label>
              <input
                required
                minLength={3}
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                placeholder="Brief summary of the issue"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">Message</label>
              <textarea
                required
                minLength={10}
                rows={4}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                placeholder="Share details so we can resolve this quickly..."
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
              Submit Ticket
            </button>
          </form>
        </Card>
      )}

      {tab === "mine" && user && (
        <div className="space-y-3">
          {loadingTickets ? (
            <div className="py-10 text-center text-sm text-slate-500">
              <Loader2 className="mx-auto h-5 w-5 animate-spin" />
            </div>
          ) : tickets.length === 0 ? (
            <Card className="p-8 text-center text-sm text-slate-500">
              You haven&apos;t submitted any support tickets yet.
            </Card>
          ) : (
            tickets.map((t) => (
              <Card key={t.id} className="p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-slate-900">{t.subject}</h3>
                  <Badge variant={t.status === "resolved" ? "emerald" : t.status === "in_progress" ? "amber" : "indigo"}>
                    {t.status.replace("_", " ")}
                  </Badge>
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  Category: {t.category.replace("_", " ")} · {t.created_at ? new Date(t.created_at).toLocaleString() : ""}
                </p>
                <p className="mt-2 text-sm text-slate-700">{t.message}</p>
                {t.admin_reply && (
                  <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
                    <span className="font-semibold">Support Reply: </span>
                    {t.admin_reply}
                  </div>
                )}
              </Card>
            ))
          )}
        </div>
      )}
    </div>
  );
}
