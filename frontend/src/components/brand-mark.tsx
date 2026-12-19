export function BrandMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className={className}
    >
      <rect
        x="3"
        y="3"
        width="26"
        height="26"
        rx="5.5"
        stroke="currentColor"
        strokeWidth="2.4"
      />
      <path
        d="M3.6 9.2L9.2 3.6M22.8 3.6L28.4 9.2M28.4 22.8L22.8 28.4M9.2 28.4L3.6 22.8"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <line
        x1="3"
        y1="16"
        x2="29"
        y2="16"
        stroke="currentColor"
        strokeWidth="2.2"
      />
      <circle
        cx="16"
        cy="16"
        r="5.6"
        stroke="currentColor"
        strokeWidth="2.2"
      />
      <circle cx="16" cy="16" r="2.2" fill="currentColor" />
    </svg>
  );
}
