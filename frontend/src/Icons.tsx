/** Small line icons (16 px, currentColor) for the editor's toolbars. */
type P = { size?: number };
const svg = (path: React.ReactNode, { size = 16 }: P = {}) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden focusable="false">
    {path}
  </svg>
);
export const IconPlay = (p: P) => svg(<path d="M7 4.5v15l12-7.5z" fill="currentColor" />, p);
export const IconPause = (p: P) => svg(<><rect x="6" y="4.5" width="4" height="15" rx="1" fill="currentColor" /><rect x="14" y="4.5" width="4" height="15" rx="1" fill="currentColor" /></>, p);
export const IconToStart = (p: P) => svg(<><path d="M6 5v14" /><path d="M18 5.5v13L8.5 12z" fill="currentColor" /></>, p);
export const IconFrameBack = (p: P) => svg(<><path d="M15 6l-6 6 6 6" /><path d="M19 6v12" /></>, p);
export const IconFrameFwd = (p: P) => svg(<><path d="M9 6l6 6-6 6" /><path d="M5 6v12" /></>, p);
export const IconPrev = (p: P) => svg(<path d="M15 6l-6 6 6 6" />, p);
export const IconNext = (p: P) => svg(<path d="M9 6l6 6-6 6" />, p);
export const IconCheck = (p: P) => svg(<path d="M5 12.5l4.5 4.5L19 7.5" />, p);
export const IconTrash = (p: P) => svg(<><path d="M4 7h16" /><path d="M9 7V4.5h6V7" /><path d="M6.5 7l1 12.5h9l1-12.5" /><path d="M10 11v5M14 11v5" /></>, p);
export const IconScissors = (p: P) => svg(<><circle cx="6" cy="6.5" r="2.5" /><circle cx="6" cy="17.5" r="2.5" /><path d="M8 8l12 9M8 16l12-9" /></>, p);
export const IconJoin = (p: P) => svg(<><path d="M12 3v6M12 15v6" /><path d="M8 9h8v6H8z" /></>, p);
export const IconStart = (p: P) => svg(<><path d="M4 20h16" strokeDasharray="2 3" /><path d="M12 4v12" /><path d="M8 12l4 4 4-4" /></>, p);
export const IconEnd = (p: P) => svg(<><path d="M4 20h16" strokeDasharray="2 3" /><path d="M12 16V4" /><path d="M8 8l4-4 4 4" /></>, p);
export const IconAlign = (p: P) => svg(<><path d="M3 18h18" /><path d="M6 18V8M12 18V5M18 18v-9" /></>, p);
export const IconPlus = (p: P) => svg(<path d="M12 5v14M5 12h14" />, p);
export const IconUndo = (p: P) => svg(<><path d="M9 14L4 9l5-5" /><path d="M4 9h10a6 6 0 010 12h-3" /></>, p);
export const IconFlag = (p: P) => svg(<><path d="M5 21V4" /><path d="M5 4h11l-2 4 2 4H5" fill="currentColor" fillOpacity=".25" /></>, p);
export const IconEye = (p: P) => svg(<><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></>, p);
export const IconEyeOff = (p: P) => svg(<><path d="M3 3l18 18" /><path d="M10.6 5.1A10 10 0 0112 5c6.4 0 10 7 10 7a17 17 0 01-3.2 4M6.6 6.6A17 17 0 002 12s3.6 7 10 7a9.7 9.7 0 005.4-1.6" /><path d="M9.9 9.9a3 3 0 004.2 4.2" /></>, p);
export const IconHelp = (p: P) => svg(<><circle cx="12" cy="12" r="9.5" /><path d="M9.5 9.5a2.5 2.5 0 115 .5c0 1.7-2.5 2-2.5 3.5" /><path d="M12 17h.01" strokeWidth={3} /></>, p);
