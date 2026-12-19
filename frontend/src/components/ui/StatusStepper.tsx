import { Check, Clock, RotateCcw } from "lucide-react";

interface StatusStepperProps {
  status: string;
}

export function StatusStepper({ status }: StatusStepperProps) {
  const isRefunded = status === "expired_refunded";
  const isCredited = status === "expired_credited";
  const isRoleClosed = status === "refunded_job_closed";

  const steps = isRefunded || isCredited || isRoleClosed
    ? [
        { key: "held", label: "Escrow Held", state: "done" as const },
        { key: "broadcast", label: "Broadcast", state: "done" as const },
        {
          key: "refunded",
          label: isRoleClosed
            ? "Role Closed • Credited to Wallet"
            : isCredited
              ? "Expired • Credited to Wallet"
              : "Expired & Auto-Refunded",
          state: "warn" as const,
        },
      ]
    : [
        { key: "held", label: "Escrow Held", state: "done" as const },
        {
          key: "broadcast",
          label: "Broadcast to Referrers",
          state: ["open_for_referrers", "claimed_in_progress", "referral_submitted"].includes(status)
            ? ("done" as const)
            : ("pending" as const),
        },
        {
          key: "claimed",
          label: "Claimed by Employee",
          state: ["claimed_in_progress", "referral_submitted"].includes(status)
            ? ("done" as const)
            : ("pending" as const),
        },
        {
          key: "submitted",
          label: "Referral Submitted",
          state: status === "referral_submitted" ? ("done" as const) : ("pending" as const),
        },
      ];

  return (
    <div className="grid grid-cols-2 gap-2 pt-2 sm:flex sm:items-center sm:gap-0">
      {steps.map((step, idx) => (
        <div key={step.key} className="flex flex-1 items-center">
          <div className="flex items-center gap-2">
            <span
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs font-bold ${
                step.state === "warn"
                  ? "border-amber-300 bg-amber-100 text-amber-800"
                  : step.state === "done"
                    ? "border-emerald-600 bg-emerald-600 text-white"
                    : "border-slate-300 bg-white text-slate-400"
              }`}
            >
              {step.state === "warn" ? (
                <RotateCcw className="h-3.5 w-3.5" />
              ) : step.state === "done" ? (
                <Check className="h-3.5 w-3.5" />
              ) : (
                <Clock className="h-3 w-3" />
              )}
            </span>
            <span
              className={`text-xs font-medium ${
                step.state === "warn"
                  ? "text-amber-800"
                  : step.state === "done"
                    ? "text-slate-900"
                    : "text-slate-400"
              }`}
            >
              {step.label}
            </span>
          </div>
          {idx < steps.length - 1 && (
            <div
              className={`mx-3 hidden h-0.5 flex-1 rounded-full sm:block ${
                step.state === "done" ? "bg-emerald-500/60" : "bg-slate-200"
              }`}
            />
          )}
        </div>
      ))}
    </div>
  );
}
