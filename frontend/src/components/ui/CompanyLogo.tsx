import { useEffect, useState } from "react";

interface CompanyLogoProps {
  companyName: string;
  logoUrl?: string | null;
  brandColor?: string | null;
  size?: "sm" | "md" | "lg";
  className?: string;
}

const SIZE_BOX: Record<"sm" | "md" | "lg", string> = {
  sm: "h-7 w-7 rounded-lg p-1",
  md: "h-9 w-9 rounded-xl p-1.5",
  lg: "h-11 w-11 rounded-xl p-2",
};

const MONOGRAM_COLORS: Record<string, string> = {
  google: "bg-blue-600 text-white",
  amazon: "bg-amber-500 text-slate-950",
  microsoft: "bg-sky-600 text-white",
  salesforce: "bg-cyan-600 text-white",
  oracle: "bg-rose-600 text-white",
  atlassian: "bg-blue-700 text-white",
  uber: "bg-slate-950 text-white",
  adobe: "bg-red-600 text-white",
  intuit: "bg-sky-700 text-white",
  servicenow: "bg-emerald-800 text-white",
  cisco: "bg-cyan-700 text-white",
  nvidia: "bg-lime-600 text-white",
  qualcomm: "bg-indigo-700 text-white",
  paypal: "bg-blue-900 text-white",
  "walmart global tech": "bg-blue-600 text-amber-300",
  target: "bg-red-600 text-white",
  visa: "bg-indigo-900 text-amber-300",
  mastercard: "bg-orange-600 text-white",
  "goldman sachs": "bg-slate-800 text-sky-200",
  "jpmorgan chase": "bg-blue-800 text-white",
  flipkart: "bg-blue-600 text-yellow-300",
  phonepe: "bg-purple-700 text-white",
  razorpay: "bg-blue-600 text-white",
  swiggy: "bg-orange-500 text-white",
  zomato: "bg-rose-600 text-white",
};

const COMPANY_DOMAINS: Record<string, string> = {
  google: "google.com",
  amazon: "amazon.com",
  microsoft: "microsoft.com",
  salesforce: "salesforce.com",
  oracle: "oracle.com",
  atlassian: "atlassian.com",
  uber: "uber.com",
  adobe: "adobe.com",
  intuit: "intuit.com",
  servicenow: "servicenow.com",
  cisco: "cisco.com",
  nvidia: "nvidia.com",
  qualcomm: "qualcomm.com",
  paypal: "paypal.com",
  "walmart global tech": "walmart.com",
  target: "target.com",
  visa: "visa.com",
  mastercard: "mastercard.com",
  "goldman sachs": "goldmansachs.com",
  "jpmorgan chase": "jpmorganchase.com",
  flipkart: "flipkart.com",
  phonepe: "phonepe.com",
  razorpay: "razorpay.com",
  swiggy: "swiggy.com",
  zomato: "zomato.com",
};

function renderBuiltInSvg(slug: string) {
  switch (slug) {
    case "google":
      return (
        <svg viewBox="0 0 24 24" className="h-full w-full" aria-label="Google">
          <path
            fill="#4285F4"
            d="M23.745 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-8.97z"
          />
          <path
            fill="#34A853"
            d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24z"
          />
          <path
            fill="#FBBC05"
            d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14z"
          />
          <path
            fill="#EA4335"
            d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96z"
          />
        </svg>
      );

    case "microsoft":
      return (
        <svg viewBox="0 0 24 24" className="h-full w-full" aria-label="Microsoft">
          <rect x="1" y="1" width="10.2" height="10.2" fill="#F25022" rx="0.8" />
          <rect x="12.8" y="1" width="10.2" height="10.2" fill="#7FBA00" rx="0.8" />
          <rect x="1" y="12.8" width="10.2" height="10.2" fill="#00A4EF" rx="0.8" />
          <rect x="12.8" y="12.8" width="10.2" height="10.2" fill="#FFB900" rx="0.8" />
        </svg>
      );

    case "amazon":
      return (
        <svg viewBox="0 0 24 24" className="h-full w-full" aria-label="Amazon">
          <path
            fill="#111827"
            d="M15.46 13.73c-.64.48-1.58.74-2.38.74-1.12 0-2.13-.41-2.89-1.1-.06-.05-.01-.12.06-.08.82.48 1.84.77 2.89.77.71 0 1.49-.15 2.21-.45.11-.05.2.07.11.12z"
          />
          <path
            fill="#FF9900"
            d="M19.86 17.57c-2.29 1.69-5.61 2.59-8.47 2.59-4.01 0-7.62-1.48-10.35-3.95-.21-.19-.02-.46.23-.31 2.95 1.72 6.6 2.75 10.37 2.75 2.54 0 5.34-.53 7.91-1.62.39-.17.71.25.31.54z"
          />
          <path
            fill="#FF9900"
            d="M20.82 16.48c-.29-.37-1.93-.18-2.67-.09-.22.03-.26-.17-.06-.31 1.31-.92 3.45-.65 3.7-.35.25.31-.07 2.45-1.29 3.47-.19.16-.37.07-.28-.14.27-.68.89-2.21.6-2.58z"
          />
          <path
            fill="#111827"
            d="M14.77 10.16c0 .84.02 1.54-.4 2.29-.34.61-.89.99-1.5.99-.83 0-1.32-.63-1.32-1.57 0-1.85 1.66-2.18 3.22-2.18v.47zm2.18 5.28c-.14.13-.35.14-.51.05-.72-.6-.85-.88-1.25-1.45-1.19 1.22-2.04 1.58-3.59 1.58-1.83 0-3.26-1.13-3.26-3.4 0-1.77.96-2.97 2.33-3.56 1.19-.52 2.85-.62 4.12-.76v-.28c0-.52.04-1.14-.27-1.59-.27-.41-.79-.58-1.25-.58-.85 0-1.61.44-1.8 1.34-.04.2-.19.4-.39.41l-2.17-.23c-.18-.04-.38-.19-.33-.47C9.04 3.41 11.41 2.5 13.5 2.5c1.09 0 2.52.29 3.38 1.12 1.09 1.02.99 2.38.99 3.86v3.5c0 1.05.44 1.51.85 2.08.15.2.18.45-.01.6-.46.38-1.29 1.1-1.76 1.52l-.01-.01z"
          />
        </svg>
      );

    case "salesforce":
      return (
        <svg viewBox="0 0 24 24" className="h-full w-full" aria-label="Salesforce">
          <path
            fill="#00A1E0"
            d="M10.01 6.08c.82-.85 1.96-1.38 3.22-1.38 1.88 0 3.49 1.16 4.14 2.81.65-.29 1.36-.45 2.11-.45 2.77 0 5.02 2.24 5.02 5 0 2.77-2.25 5.02-5.02 5.02-.34 0-.68-.03-1-.1-.64 1.13-1.85 1.89-3.24 1.89-.62 0-1.2-.15-1.72-.42-.68 1.19-1.95 2-3.42 2-1.63 0-3.03-.99-3.63-2.4-.33.07-.67.11-1.02.11-2.54 0-4.6-2.06-4.6-4.6 0-1.92 1.18-3.57 2.85-4.26-.1-.41-.16-.83-.16-1.27 0-2.66 2.16-4.82 4.82-4.82 1.24 0 2.37.47 3.23 1.24l-.58.63z"
          />
        </svg>
      );

    case "oracle":
      return (
        <svg viewBox="0 0 24 24" className="h-full w-full" aria-label="Oracle">
          <path
            fill="#C74634"
            d="M7.5 6.5h9a5.5 5.5 0 1 1 0 11h-9a5.5 5.5 0 1 1 0-11zm0 2.6a2.9 2.9 0 1 0 0 5.8h9a2.9 2.9 0 1 0 0-5.8h-9z"
          />
        </svg>
      );

    default:
      return null;
  }
}

function getCompanyInitials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    return `${words[0][0]}${words[1][0]}`.toUpperCase();
  }
  return name.trim().slice(0, 2).toUpperCase();
}

export function CompanyLogo({
  companyName,
  logoUrl,
  brandColor,
  size = "md",
  className = "",
}: CompanyLogoProps) {
  const [imgFailed, setImgFailed] = useState(false);
  const slug = companyName.trim().toLowerCase();
  const builtInSvg = renderBuiltInSvg(slug);
  const resolvedLogoUrl =
    logoUrl ||
    (COMPANY_DOMAINS[slug]
      ? `https://www.google.com/s2/favicons?domain=${COMPANY_DOMAINS[slug]}&sz=128`
      : null);

  useEffect(() => {
    setImgFailed(false);
  }, [resolvedLogoUrl]);

  if (builtInSvg) {
    return (
      <span
        className={`inline-flex shrink-0 items-center justify-center border border-slate-200/80 bg-white shadow-2xs ${SIZE_BOX[size]} ${className}`}
      >
        {builtInSvg}
      </span>
    );
  }

  if (resolvedLogoUrl && !imgFailed) {
    return (
      <span
        className={`inline-flex shrink-0 items-center justify-center overflow-hidden border border-slate-200/80 bg-white shadow-2xs ${SIZE_BOX[size]} ${className}`}
      >
        <img
          key={resolvedLogoUrl}
          src={resolvedLogoUrl}
          alt={companyName}
          onError={() => setImgFailed(true)}
          className="h-full w-full object-contain"
        />
      </span>
    );
  }

  const fallbackClass =
    MONOGRAM_COLORS[slug] ?? (brandColor ? "text-white" : "bg-indigo-600 text-white");

  return (
    <span
      style={!MONOGRAM_COLORS[slug] && brandColor ? { backgroundColor: brandColor } : undefined}
      className={`inline-flex shrink-0 items-center justify-center font-heading text-xs font-bold shadow-2xs ${SIZE_BOX[size]} ${fallbackClass} ${className}`}
    >
      {getCompanyInitials(companyName)}
    </span>
  );
}
