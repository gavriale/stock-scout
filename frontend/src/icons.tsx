import type { ReactNode } from "react";

// Small line icons, drawn here so the page needs no icon library. All share one 24x24 grid.
function Svg({ children, size = 18 }: { children: ReactNode; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

export const HomeIcon = () => (
  <Svg>
    <path d="M4 11l8-7 8 7" />
    <path d="M6 10v9h12v-9" />
  </Svg>
);
export const DocumentIcon = () => (
  <Svg>
    <path d="M7 3h7l4 4v14H7z" />
    <path d="M14 3v4h4M9.5 12h5M9.5 16h5" />
  </Svg>
);
export const ChatIcon = () => (
  <Svg>
    <path d="M5 5h14v10H11l-4 4v-4H5z" />
  </Svg>
);
export const KeyIcon = () => (
  <Svg>
    <circle cx="8" cy="15" r="3.5" />
    <path d="M10.5 12.5L19 4M16 7l2.5 2.5" />
  </Svg>
);
export const SearchIcon = () => (
  <Svg>
    <circle cx="11" cy="11" r="6" />
    <path d="M20 20l-4-4" />
  </Svg>
);
export const BookIcon = () => (
  <Svg>
    <path d="M5 4h10a3 3 0 013 3v13H8a3 3 0 01-3-3z" />
    <path d="M5 17a3 3 0 013-3h10" />
  </Svg>
);
export const ArrowIcon = () => (
  <Svg size={15}>
    <path d="M5 12h14M13 6l6 6-6 6" />
  </Svg>
);

/** The mark in the top bar: an original spark, three rays from one point. */
export function Logo() {
  return (
    <svg width={22} height={22} viewBox="0 0 24 24" aria-hidden="true" className="logo">
      <g stroke="currentColor" strokeWidth={2.2} strokeLinecap="round">
        <path d="M12 3v7M4.5 17.5L10 13M19.5 17.5L14 13" />
        <circle cx="12" cy="12.5" r="1.6" fill="currentColor" stroke="none" />
      </g>
    </svg>
  );
}

/**
 * A line drawing for a theme card, chosen by the theme's slug. Drawn at 120x72 in the ink colour
 * so it sits on any tint. Unknown slugs get a plain ring.
 */
export function ThemeArt({ slug }: { slug: string }) {
  const art: Record<string, ReactNode> = {
    space: (
      <>
        <circle cx="60" cy="36" r="9" />
        <ellipse cx="60" cy="36" rx="30" ry="11" transform="rotate(-20 60 36)" />
        <circle cx="86" cy="26" r="2.5" fill="currentColor" />
      </>
    ),
    ai: (
      <>
        <circle cx="38" cy="36" r="5" />
        <circle cx="82" cy="20" r="5" />
        <circle cx="82" cy="52" r="5" />
        <circle cx="60" cy="36" r="5" />
        <path d="M43 36h12M64 33l14-11M64 39l14 11" />
      </>
    ),
    "nuclear-energy": (
      <>
        <circle cx="60" cy="36" r="4" fill="currentColor" />
        <ellipse cx="60" cy="36" rx="30" ry="11" />
        <ellipse cx="60" cy="36" rx="30" ry="11" transform="rotate(60 60 36)" />
        <ellipse cx="60" cy="36" rx="30" ry="11" transform="rotate(120 60 36)" />
      </>
    ),
    "quantum-computing": (
      <>
        <circle cx="50" cy="36" r="17" />
        <circle cx="70" cy="36" r="17" />
        <path d="M60 22v28" />
      </>
    ),
    "silicon-photonics": (
      <>
        <path d="M20 36h28" />
        <path d="M48 22l16 14-16 14z" />
        <path d="M64 36l30-14M64 36h30M64 36l30 14" />
      </>
    ),
    robotics: (
      <>
        <rect x="42" y="22" width="36" height="30" rx="6" />
        <circle cx="52" cy="36" r="3" />
        <circle cx="68" cy="36" r="3" />
        <path d="M60 22v-8M54 14h12M42 38h-8M78 38h8" />
      </>
    ),
  };
  return (
    <svg
      viewBox="0 0 120 72"
      width="120"
      height="72"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {art[slug] ?? <circle cx="60" cy="36" r="18" />}
    </svg>
  );
}
