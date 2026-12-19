import type { ReactNode } from "react";

interface EmptyStateProps {
  title: string;
  description: string;
  action?: ReactNode;
  icon?: ReactNode;
}

export function EmptyState({
  title,
  description,
  action,
  icon,
}: EmptyStateProps) {
  return (
    <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center shadow-xs">
      <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
        {icon ?? (
          <svg
            viewBox="0 0 48 48"
            fill="none"
            className="h-9 w-9"
            aria-hidden="true"
          >
            <rect
              x="8"
              y="10"
              width="32"
              height="28"
              rx="6"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeDasharray="4 3"
            />
            <path
              d="M16 22h16M16 28h10"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
            />
            <circle cx="35" cy="13" r="5" fill="#4F46E5" />
            <path
              d="M33 13l1.4 1.4 2.8-2.8"
              stroke="#fff"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        )}
      </div>
      <h3 className="mt-4 text-base font-bold tracking-tight text-slate-900">
        {title}
      </h3>
      <p className="mx-auto mt-1.5 max-w-md text-sm text-slate-500">
        {description}
      </p>
      {action && <div className="mt-5 flex justify-center">{action}</div>}
    </div>
  );
}
