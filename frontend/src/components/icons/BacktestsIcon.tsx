import type { SVGProps } from 'react';

/** Inline backtests (chart with a rewind arrow) glyph. Sized via className. */
export function BacktestsIcon({
  className = 'h-5 w-5',
  ...props
}: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={className}
      {...props}
    >
      <path d="M3 3v18h18" />
      <path d="M7 15l4-4 3 3 6-7" />
      <path d="M12 5H7m2-2L7 5l2 2" />
    </svg>
  );
}

export default BacktestsIcon;
