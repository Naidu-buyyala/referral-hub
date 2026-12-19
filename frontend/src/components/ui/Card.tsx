import type { HTMLAttributes, ReactNode } from "react";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  className?: string;
  interactive?: boolean;
  padding?: "none" | "sm" | "md" | "lg";
}

const PADDING = {
  none: "",
  sm: "p-4",
  md: "p-5",
  lg: "p-6",
};

export function Card({
  children,
  className = "",
  interactive = false,
  padding = "md",
  ...rest
}: CardProps) {
  return (
    <div
      {...rest}
      className={`rounded-2xl border border-slate-200/80 bg-white shadow-xs ${
        interactive
          ? "transition-all duration-200 hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-md"
          : ""
      } ${PADDING[padding]} ${className}`}
    >
      {children}
    </div>
  );
}
