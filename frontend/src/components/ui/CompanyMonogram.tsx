const COMPANY_STYLES: Record<
  string,
  { monogram: string; box: string; pill: string }
> = {
  Google: {
    monogram: "G",
    box: "bg-blue-600 text-white",
    pill: "border-blue-200 bg-blue-50 text-blue-700",
  },
  Amazon: {
    monogram: "A",
    box: "bg-amber-500 text-slate-950",
    pill: "border-amber-200 bg-amber-50 text-amber-800",
  },
  Microsoft: {
    monogram: "M",
    box: "bg-sky-600 text-white",
    pill: "border-sky-200 bg-sky-50 text-sky-700",
  },
  Salesforce: {
    monogram: "S",
    box: "bg-cyan-600 text-white",
    pill: "border-cyan-200 bg-cyan-50 text-cyan-800",
  },
  Oracle: {
    monogram: "O",
    box: "bg-rose-600 text-white",
    pill: "border-rose-200 bg-rose-50 text-rose-700",
  },
};

export function CompanyMonogram({
  company,
  size = "sm",
}: {
  company: string;
  size?: "sm" | "md";
}) {
  const style = COMPANY_STYLES[company] ?? {
    monogram: company.slice(0, 1).toUpperCase(),
    box: "bg-slate-800 text-white",
    pill: "border-slate-200 bg-slate-100 text-slate-700",
  };

  const dims = size === "md" ? "h-9 w-9 text-sm" : "h-6 w-6 text-xs";

  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center rounded-lg font-heading font-bold shadow-2xs ${dims} ${style.box}`}
    >
      {style.monogram}
    </span>
  );
}

export function getCompanyPillClass(company: string): string {
  return (
    COMPANY_STYLES[company]?.pill ??
    "border-slate-200 bg-slate-100 text-slate-700"
  );
}
