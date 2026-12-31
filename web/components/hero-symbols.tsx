import type { ReactNode } from "react"

function HeroSymbol({ children, viewBox = "0 0 48 48" }: { children: ReactNode; viewBox?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox={viewBox}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.1}
      className="size-11 text-[#30302e] sm:size-12"
    >
      {children}
    </svg>
  )
}

export function DelegateSymbol() {
  return (
    <HeroSymbol>
      <rect x="8" y="8" width="14" height="14" />
      <rect x="26" y="8" width="14" height="14" />
      <rect x="8" y="26" width="14" height="14" />
      <path d="M26 26H40V40H26Z M26 40L40 26" />
    </HeroSymbol>
  )
}

export function ConnectSymbol() {
  return (
    <HeroSymbol viewBox="-1.5 -1.5 51 51">
      <circle cx="24" cy="24" r="5" />
      <circle cx="24" cy="24" r="12" />
      <circle cx="24" cy="24" r="20" strokeDasharray="28 5" />
    </HeroSymbol>
  )
}

export function ResumeSymbol() {
  return (
    <HeroSymbol>
      <path
        d="M6 8L22 24L6 40 M18 8L34 24L18 40 M30 8L46 24L30 40"
        transform="translate(-2 0)"
      />
    </HeroSymbol>
  )
}
