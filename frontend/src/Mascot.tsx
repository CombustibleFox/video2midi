/** Little cartoon characters for the playful themes. Original artwork. */
export default function Mascot({ kind, size = 56 }: { kind: "car" | "fish" | "fox" | "fennec"; size?: number }) {
  if (kind === "fennec") return <Fennec size={size} />;
  if (kind === "car") {
    return (
      <svg className="mascot" width={size * 1.5} height={size} viewBox="0 0 150 100" role="img" aria-label="A little purple car">
        <ellipse cx="75" cy="92" rx="58" ry="5" fill="#000" opacity=".15" />
        {/* body */}
        <path d="M12 62 Q12 40 34 38 L52 38 Q58 22 76 22 Q96 22 102 38 L120 40 Q140 44 140 62 L140 72 Q140 78 134 78 L18 78 Q12 78 12 72 Z"
          fill="#8a3fd1" stroke="#2b1245" strokeWidth="4" strokeLinejoin="round" />
        {/* window */}
        <path d="M58 38 Q63 28 76 28 Q90 28 95 38 Z" fill="#bfe9ff" stroke="#2b1245" strokeWidth="3.5" strokeLinejoin="round" />
        <path d="M70 31 L66 37" stroke="#fff" strokeWidth="3" strokeLinecap="round" opacity=".8" />
        {/* eyes as headlights */}
        <circle cx="112" cy="55" r="12" fill="#fff" stroke="#2b1245" strokeWidth="3.5" />
        <circle cx="115" cy="56" r="5.5" fill="#2b1245" />
        <circle cx="117" cy="54" r="1.8" fill="#fff" />
        {/* smile grille */}
        <path d="M118 70 Q130 74 138 66" fill="none" stroke="#2b1245" strokeWidth="3.5" strokeLinecap="round" />
        {/* stripe + bumper */}
        <path d="M14 66 L100 66" stroke="#ffcf3f" strokeWidth="4" strokeLinecap="round" />
        <rect x="132" y="68" width="12" height="7" rx="3" fill="#ffcf3f" stroke="#2b1245" strokeWidth="3" />
        {/* wheels */}
        {[38, 112].map((x) => (
          <g key={x} className="wheel" style={{ transformOrigin: `${x}px 80px` }}>
            <circle cx={x} cy="80" r="14" fill="#2b2b3a" stroke="#161621" strokeWidth="3" />
            <circle cx={x} cy="80" r="6" fill="#ddd" />
            <path d={`M${x - 9} 80 H${x + 9} M${x} 71 V89`} stroke="#9a9ab0" strokeWidth="2" />
          </g>
        ))}
      </svg>
    );
  }
  if (kind === "fox") {
    return (
      <svg className="mascot" width={size * 1.5} height={size} viewBox="0 0 150 100" role="img" aria-label="A friendly orange fox">
        <ellipse cx="72" cy="94" rx="52" ry="4.5" fill="#000" opacity=".15" />
        {/* bushy tail with a white tip */}
        <g className="tail" style={{ transformOrigin: "40px 58px" }}>
          <path d="M44 64 Q8 66 6 36 Q4 20 18 14 Q16 30 30 40 Q44 48 50 54 Z" fill="#f2711c" stroke="#4a2410" strokeWidth="3.5" strokeLinejoin="round" />
          <path d="M18 14 Q4 20 6 36 Q8 44 14 48 Q12 34 24 28 Q16 24 18 14 Z" fill="#fff6e8" stroke="#4a2410" strokeWidth="3" strokeLinejoin="round" />
        </g>
        {/* back legs and front legs */}
        <g className="leg" style={{ transformOrigin: "52px 70px" }}><path d="M46 68 L44 90 L58 90 L60 68 Z" fill="#f2711c" stroke="#4a2410" strokeWidth="3.5" strokeLinejoin="round" /><path d="M43 83 L44 90 L58 90 L59 83 Z" fill="#4a2410" /></g>
        <g className="leg l2" style={{ transformOrigin: "100px 70px" }}><path d="M92 68 L92 90 L106 90 L106 68 Z" fill="#f2711c" stroke="#4a2410" strokeWidth="3.5" strokeLinejoin="round" /><path d="M91 83 L92 90 L106 90 L107 83 Z" fill="#4a2410" /></g>
        {/* body */}
        <ellipse cx="74" cy="58" rx="40" ry="24" fill="#f2711c" stroke="#4a2410" strokeWidth="4" />
        <path d="M92 70 Q80 80 58 72 Q80 76 92 70 Z" fill="#fff6e8" />
        <path d="M98 50 Q112 62 100 76 Q92 70 92 60 Z" fill="#fff6e8" opacity=".95" />
        {/* head */}
        <path d="M96 30 L100 8 L112 24 Q122 22 132 28 L146 44 Q148 52 138 54 Q120 62 104 56 Q92 50 96 30 Z" fill="#f2711c" stroke="#4a2410" strokeWidth="4" strokeLinejoin="round" />
        <path d="M100 8 L104 22 L112 24 Z" fill="#4a2410" />
        <path d="M118 44 Q132 56 146 46 Q140 56 126 58 Q112 58 118 44 Z" fill="#fff6e8" />
        <ellipse cx="146" cy="45" rx="4.2" ry="3.4" fill="#2b1608" />
        <circle cx="120" cy="38" r="5.5" fill="#fff" stroke="#4a2410" strokeWidth="2.5" />
        <circle cx="122" cy="38.5" r="2.8" fill="#2b1608" /><circle cx="123" cy="37.3" r="1" fill="#fff" />
        <path d="M130 52 Q137 55 142 51" fill="none" stroke="#4a2410" strokeWidth="2.6" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg className="mascot" width={size * 1.5} height={size} viewBox="0 0 150 100" role="img" aria-label="A friendly yellow fish">
      {/* tail */}
      <path d="M26 50 L4 28 Q0 50 4 72 Z" fill="#ff9a2e" stroke="#7a3a00" strokeWidth="3.5" strokeLinejoin="round" className="tail" style={{ transformOrigin: "26px 50px" }} />
      {/* fins */}
      <path d="M62 24 Q76 6 92 24 Z" fill="#ff9a2e" stroke="#7a3a00" strokeWidth="3.5" strokeLinejoin="round" />
      <path d="M62 78 Q74 94 90 78 Z" fill="#ff9a2e" stroke="#7a3a00" strokeWidth="3.5" strokeLinejoin="round" />
      {/* body */}
      <ellipse cx="80" cy="51" rx="52" ry="31" fill="#ffd23f" stroke="#7a3a00" strokeWidth="4" />
      <path d="M52 26 Q46 51 52 76" fill="none" stroke="#ff9a2e" strokeWidth="5" strokeLinecap="round" opacity=".7" />
      {/* red pigtail ribbons */}
      <path d="M96 22 Q112 6 122 16 Q114 22 106 20" fill="#e5322d" stroke="#7a1010" strokeWidth="3" strokeLinejoin="round" />
      <path d="M100 78 Q116 94 126 84 Q118 78 110 80" fill="#e5322d" stroke="#7a1010" strokeWidth="3" strokeLinejoin="round" />
      {/* face */}
      <circle cx="108" cy="44" r="10" fill="#fff" stroke="#7a3a00" strokeWidth="3.5" />
      <circle cx="111" cy="45" r="5" fill="#1b2a4a" />
      <circle cx="113" cy="43" r="1.7" fill="#fff" />
      <path d="M110 62 Q122 68 130 58" fill="none" stroke="#7a3a00" strokeWidth="3.5" strokeLinecap="round" />
      <circle cx="98" cy="58" r="5" fill="#ff8a8a" opacity=".6" />
    </svg>
  );
}

const INK = "#2d2a4a";

/** A grown-up fennec fox heroine: golden fur, giant ears, white-tipped tail, navy leotard with orange chevrons. */
function Fennec({ size }: { size: number }) {
  const fur = "#f2bf4f", light = "#f9dc8c", white = "#fffaf0", navy = "#1f3b4d", orange = "#f07a1a", gold = "#ffc23d", amber = "#e89a1c";
  const arm = (d: string) => (
    <>
      <path d={d} fill="none" stroke={INK} strokeWidth="6.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d={d} fill="none" stroke={fur} strokeWidth="3.6" strokeLinecap="round" strokeLinejoin="round" />
    </>
  );
  return (
    <svg className="mascot" width={size * 1.5} height={size} viewBox="0 0 150 100" role="img" aria-label="A fennec fox heroine in a navy and orange chevron leotard">
      <ellipse cx="76" cy="97" rx="24" ry="2.8" fill="#000" opacity=".15" />
      {/* big fluffy tail with a white tip */}
      <g className="tail" style={{ transformOrigin: "66px 64px" }}>
        <path d="M67 66 Q48 74 36 86 Q22 91 19 77 Q17 61 29 50 Q30 45 34 46 Q36 43 40 45 Q43 44 43 48 Q45 59 52 61 Q60 62 66 59 Z" fill={fur} stroke={INK} strokeWidth="2.6" strokeLinejoin="round" />
        <path d="M29 50 Q30 45 34 46 Q36 43 40 45 Q43 44 43 48 Q44 54 46 57 Q34 58 27 68 Q23 59 29 50 Z" fill={white} />
        <path d="M40 76 Q50 70 60 66" fill="none" stroke={amber} strokeWidth="1.5" strokeLinecap="round" opacity=".7" />
      </g>
      {/* long legs with white socks of fur */}
      <g className="leg" style={{ transformOrigin: "70px 66px" }}>
        <path d="M61.5 64 Q60 74 66.5 82 L68 92 L73.5 92 L74 82 Q77.5 73 76.5 67 Z" fill={fur} stroke={INK} strokeWidth="2.4" strokeLinejoin="round" />
        <path d="M66.8 84 L68 92 L73.5 92 L73.9 84 Q70.5 86 66.8 84 Z" fill={white} />
        <ellipse cx="70.5" cy="94" rx="4.4" ry="2.3" fill={white} stroke={INK} strokeWidth="2.2" />
      </g>
      <g className="leg l2" style={{ transformOrigin: "82px 66px" }}>
        <path d="M90.5 64 Q92 74 85.5 82 L84 92 L78.5 92 L78 82 Q74.5 73 75.5 67 Z" fill={fur} stroke={INK} strokeWidth="2.4" strokeLinejoin="round" />
        <path d="M85.2 84 L84 92 L78.5 92 L78.1 84 Q81.5 86 85.2 84 Z" fill={white} />
        <ellipse cx="81.5" cy="94" rx="4.4" ry="2.3" fill={white} stroke={INK} strokeWidth="2.2" />
      </g>
      {/* arm resting on her hip (behind the body) */}
      {arm("M67 45 Q60 50 60.5 56 Q61 60 66 61")}
      <circle cx="66.5" cy="60.5" r="2.6" fill={white} stroke={INK} strokeWidth="1.8" />
      {/* hourglass leotard: navy with orange chevrons and gold trim */}
      <path d="M67 43 Q76 41 85 43 Q88.5 46 87.5 50.5 Q85 53.5 81.5 56.5 Q89.5 60 91 65 L80.5 70 L76 72.5 L71.5 70 L61 65 Q62.5 60 70.5 56.5 Q67 53.5 64.5 50.5 Q63.5 46 67 43 Z"
        fill={navy} stroke={INK} strokeWidth="2.6" strokeLinejoin="round" />
      <path d="M67.5 44 L76 53.5 L84.5 44 L86.6 47.5 L76 59 L65.4 47.5 Z" fill={orange} stroke={gold} strokeWidth="1.1" strokeLinejoin="round" />
      <path d="M70.5 58.5 L76 64.5 L81.5 58.5 L83.4 61.5 L76 68.5 L68.6 61.5 Z" fill={orange} stroke={gold} strokeWidth="1.1" strokeLinejoin="round" />
      <path d="M61.8 65.3 L71.5 69.6 L76 72 L80.5 69.6 L90.2 65.3" fill="none" stroke={gold} strokeWidth="1.3" strokeLinejoin="round" />
      {/* orange shoulder panels */}
      <path d="M67 43 L63.6 47 L65.2 50 L69 45 Z" fill={orange} stroke={INK} strokeWidth="1.3" strokeLinejoin="round" />
      <path d="M85 43 L88.4 47 L86.8 50 L83 45 Z" fill={orange} stroke={INK} strokeWidth="1.3" strokeLinejoin="round" />
      {/* waving arm */}
      <g className="wave" style={{ transformOrigin: "85px 45px" }}>
        {arm("M85 45 Q94 45 98 39 Q100.5 34 102 30")}
        <circle cx="102.3" cy="28.3" r="3" fill={white} stroke={INK} strokeWidth="2" />
      </g>
      {/* neck, high collar, white chest fluff */}
      <path d="M73 36 L79 36 L79.5 42 L72.5 42 Z" fill={fur} stroke={INK} strokeWidth="2" />
      <path d="M71.5 40 L80.5 40 L82 43 L76 45 L70 43 Z" fill={navy} stroke={INK} strokeWidth="1.8" strokeLinejoin="round" />
      <path d="M73.5 40.2 L75 38 L76 40.2 L77 38 L78.5 40.2 Z" fill={white} />
      {/* the giant ears, fluffy inside */}
      <path d="M70 25 Q57 10 44 0 Q44 17 66 33 Z" fill={fur} stroke={INK} strokeWidth="2.6" strokeLinejoin="round" />
      <path d="M67 26 Q57 15 48 7 Q49 19 64 30 Z" fill="#ffe3c4" />
      <path d="M50 11 L55 15 M53 19 L58 22" stroke={white} strokeWidth="1.8" strokeLinecap="round" />
      <path d="M82 25 Q95 10 108 0 Q108 17 86 33 Z" fill={fur} stroke={INK} strokeWidth="2.6" strokeLinejoin="round" />
      <path d="M85 26 Q95 15 104 7 Q103 19 88 30 Z" fill="#ffe3c4" />
      <path d="M102 11 L97 15 M99 19 L94 22" stroke={white} strokeWidth="1.8" strokeLinecap="round" />
      <g transform="translate(76 37) scale(1.3) translate(-76 -37)">
        {/* head: a slim, grown-up face with cheek fluff and a white muzzle */}
        <path d="M66 29 Q66 20 76 19.5 Q86 20 86 29 L89 32 L85.5 33 L86.5 35.5 Q82 39.5 76 39.5 Q70 39.5 65.5 35.5 L66.5 33 L63 32 Z" fill={fur} stroke={INK} strokeWidth="1.9" strokeLinejoin="round" />
        <path d="M70 34 Q73 31.5 76 33 Q79 31.5 82 34 Q80 38.5 76 38.5 Q72 38.5 70 34 Z" fill={white} />
        {/* messy tufts on top, bangs swept over the forehead */}
        <path d="M71 20.5 Q71 15.5 74 14 Q73.5 17 75.5 19 Q77 14.5 81 15 Q78.5 17 79.5 20 Z" fill={light} stroke={INK} strokeWidth="1.5" strokeLinejoin="round" />
        <path d="M66.2 27.5 Q66 20 76 19.6 Q85.5 20 85.8 26 Q83 23.2 80.5 25.2 Q80 22.6 77 24.6 Q75.5 22 72.5 25.4 Q71 23.4 68.5 25.5 Q67.5 26 66.2 27.5 Z" fill={light} stroke={INK} strokeWidth="1.5" strokeLinejoin="round" />
        {/* amber eyes with lashes */}
        {[71.6, 80.4].map((x, i) => (
          <g key={x}>
            <path d={`M${x - 3} 29.6 Q${x - 2.6} 26.2 ${x} 26.3 Q${x + 2.6} 26.2 ${x + 3} 29.6 Q${x} 32.2 ${x - 3} 29.6 Z`} fill={amber} stroke={INK} strokeWidth="1.1" strokeLinejoin="round" />
            <ellipse cx={x} cy="29.4" rx="1.25" ry="1.9" fill={INK} />
            <circle cx={x + 0.8} cy="28.2" r=".75" fill="#fff" />
            <path d={i ? `M${x + 2.8} 28.2 L${x + 4.4} 26.8` : `M${x - 2.8} 28.2 L${x - 4.4} 26.8`} stroke={INK} strokeWidth="1.1" strokeLinecap="round" />
          </g>
        ))}
        <ellipse cx="76" cy="33.6" rx="1.4" ry="1" fill={INK} />
        <path d="M74 35.7 Q76 37.4 78 35.7" fill="none" stroke={INK} strokeWidth="1" strokeLinecap="round" />
        <ellipse cx="69.2" cy="33.4" rx="1.8" ry="1.1" fill={orange} opacity=".35" />
        <ellipse cx="82.8" cy="33.4" rx="1.8" ry="1.1" fill={orange} opacity=".35" />
      </g>
    </svg>
  );
}
