export function SkeletonCard({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-3.5">
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs"
        >
          <div className="flex items-start justify-between gap-4">
            <div className="flex-1 space-y-3">
              <div className="flex gap-2">
                <div className="skeleton-shimmer h-5 w-20 rounded-full" />
                <div className="skeleton-shimmer h-5 w-24 rounded-full" />
                <div className="skeleton-shimmer h-5 w-16 rounded-full" />
              </div>
              <div className="skeleton-shimmer h-6 w-2/3 rounded-lg" />
              <div className="skeleton-shimmer h-4 w-1/2 rounded-md" />
              <div className="flex gap-1.5 pt-1">
                <div className="skeleton-shimmer h-5 w-14 rounded-md" />
                <div className="skeleton-shimmer h-5 w-16 rounded-md" />
                <div className="skeleton-shimmer h-5 w-12 rounded-md" />
              </div>
            </div>
            <div className="hidden flex-col gap-2 sm:flex">
              <div className="skeleton-shimmer h-9 w-28 rounded-xl" />
              <div className="skeleton-shimmer h-9 w-28 rounded-xl" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
