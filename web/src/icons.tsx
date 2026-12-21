// Line icons for the toolbar: 24x24, drawn with the current text colour. No icon library: a few paths.
import type { ReactNode } from "react";

const Svg = ({ children }: { children: ReactNode }) => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    {children}
  </svg>
);

export const IconSelect = () => (
  <Svg><path d="M4 3l7 17 2.5-7L21 10.5z" /></Svg>
);

export const IconPan = () => (
  <Svg>
    <path d="M18 11V6a2 2 0 0 0-4 0v5" /><path d="M14 10V4a2 2 0 0 0-4 0v6" /><path d="M10 10.5V6a2 2 0 0 0-4 0v8" />
    <path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.9-6-2.4l-3.6-3.6a2 2 0 0 1 2.8-2.8L7 15" />
  </Svg>
);

export const IconLine = () => (
  <Svg><circle cx="5" cy="19" r="2" /><circle cx="19" cy="5" r="2" /><path d="M6.5 17.5l11-11" /></Svg>
);

export const IconArea = () => (
  <Svg><path d="M4 7l6-4 10 5-2 11-12 2z" /><circle cx="4" cy="7" r="1" /><circle cx="20" cy="8" r="1" /></Svg>
);

export const IconCount = () => (
  <Svg><circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="2.5" fill="currentColor" /></Svg>
);

export const IconScale = () => (
  <Svg>
    <path d="M3 8l13 13 5-5L8 3z" /><path d="M7 7l2 2" /><path d="M10 10l1.5 1.5" /><path d="M13 13l2 2" />
  </Svg>
);

export const IconUndo = () => (
  <Svg><path d="M9 14L4 9l5-5" /><path d="M4 9h11a5 5 0 0 1 0 10h-3" /></Svg>
);
