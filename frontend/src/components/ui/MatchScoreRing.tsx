interface MatchScoreRingProps {
  score: number;
  size?: number;
  strokeWidth?: number;
  label?: string;
}

export function MatchScoreRing({
  score,
  size = 76,
  strokeWidth = 7,
  label = "Match",
}: MatchScoreRingProps) {
  const clamped = Math.max(0, Math.min(100, score));
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (clamped / 100) * circumference;

  const strokeColor =
    clamped >= 75
      ? "#059669" // emerald-600
      : clamped >= 50
        ? "#4F46E5" // indigo-600
        : "#D97706"; // amber-600

  const textColor =
    clamped >= 75
      ? "text-emerald-700"
      : clamped >= 50
        ? "text-indigo-700"
        : "text-amber-700";

  return (
    <div
      className="relative inline-flex shrink-0 items-center justify-center"
      style={{ width: size, height: size }}
    >
      <svg width={size} height={size} className="-rotate-90">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="transparent"
          stroke="#E2E8F0"
          strokeWidth={strokeWidth}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="transparent"
          stroke={strokeColor}
          strokeWidth={strokeWidth}
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          strokeLinecap="round"
          className="transition-all duration-500 ease-out"
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center leading-none">
        <span className={`font-mono text-base font-bold tabular-nums ${textColor}`}>
          {clamped}%
        </span>
        {label && (
          <span className="mt-0.5 text-[9px] font-semibold tracking-wider text-slate-400 uppercase">
            {label}
          </span>
        )}
      </div>
    </div>
  );
}
