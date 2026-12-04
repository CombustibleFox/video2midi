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

/** A fennec fox girl in a geometric dress: huge ears, black-tipped tail, triangle bow. */
function Fennec({ size }: { size: number }) {
  const fur = "#f3d3a0", cream = "#fff4e2", pink = "#f7a8b8", teal = "#1aa39a", coral = "#e85d75", gold = "#ffc23d";
  return (
    <svg className="mascot" width={size * 1.5} height={size} viewBox="0 0 150 100" role="img" aria-label="A fennec fox girl in a geometric dress">
      <ellipse cx="78" cy="96" rx="30" ry="3.5" fill="#000" opacity=".15" />
      {/* fluffy tail with a black tip */}
      <g className="tail" style={{ transformOrigin: "64px 82px" }}>
        <path d="M66 84 Q40 90 30 74 Q24 62 32 52 Q34 64 46 70 Q58 74 66 76 Z" fill={fur} stroke={INK} strokeWidth="3" strokeLinejoin="round" />
        <path d="M32 52 Q24 62 30 74 Q31 76 33 78 Q30 66 38 58 Q34 56 32 52 Z" fill="#4a3426" stroke={INK} strokeWidth="2.5" strokeLinejoin="round" />
      </g>
      {/* legs and little coral shoes */}
      <g className="leg" style={{ transformOrigin: "72px 84px" }}>
        <path d="M69 84 L69 92 L76 92 L76 84 Z" fill={fur} stroke={INK} strokeWidth="2.5" />
        <path d="M66 92 L77 92 L77 96 L66 96 Z" fill={coral} stroke={INK} strokeWidth="2.5" strokeLinejoin="round" />
      </g>
      <g className="leg l2" style={{ transformOrigin: "84px 84px" }}>
        <path d="M80 84 L80 92 L87 92 L87 84 Z" fill={fur} stroke={INK} strokeWidth="2.5" />
        <path d="M79 92 L90 92 L90 96 L79 96 Z" fill={coral} stroke={INK} strokeWidth="2.5" strokeLinejoin="round" />
      </g>
      {/* A-line dress: teal, zigzag hem, a row of triangles, a diamond-check bodice */}
      <path d="M68 62 L88 62 L98 87 L58 87 Z" fill={teal} stroke={INK} strokeWidth="3" strokeLinejoin="round" />
      <path d="M60 82 L64 78 L68 82 L72 78 L76 82 L80 78 L84 82 L88 78 L92 82 L96 78 L97.4 83.5 L59 83.5 Z" fill={gold} />
      <path d="M58.6 86 L97.4 86" stroke={INK} strokeWidth="1" opacity=".4" />
      {[66, 74, 82, 90].map((x, i) => (
        <path key={x} d={`M${x - 3} 76 L${x} 71 L${x + 3} 76 Z`} fill={i % 2 ? gold : coral} stroke={INK} strokeWidth="1.2" strokeLinejoin="round" />
      ))}
      <path d="M78 63 L83 68 L78 73 L73 68 Z" fill={cream} stroke={INK} strokeWidth="1.5" strokeLinejoin="round" />
      <path d="M78 66 L80 68 L78 70 L76 68 Z" fill={coral} />
      {/* arms, one waving */}
      <path d="M69 65 Q62 70 60 76" fill="none" stroke={INK} strokeWidth="7.5" strokeLinecap="round" />
      <path d="M69 65 Q62 70 60 76" fill="none" stroke={fur} strokeWidth="4.5" strokeLinecap="round" />
      <g className="wave" style={{ transformOrigin: "87px 65px" }}>
        <path d="M87 65 Q100 66 108 57" fill="none" stroke={INK} strokeWidth="7.5" strokeLinecap="round" />
        <path d="M87 65 Q100 66 108 57" fill="none" stroke={fur} strokeWidth="4.5" strokeLinecap="round" />
        <circle cx="109" cy="55.5" r="4.2" fill={fur} stroke={INK} strokeWidth="2.5" />
      </g>
      {/* triangle collar */}
      <path d="M69 61 L87 61 L78 67 Z" fill={gold} stroke={INK} strokeWidth="2" strokeLinejoin="round" />
      {/* the famous ears */}
      <path d="M66 36 Q44 14 24 3 Q26 26 52 50 Z" fill={fur} stroke={INK} strokeWidth="3" strokeLinejoin="round" />
      <path d="M62 37 Q46 21 31 12 Q33 28 52 45 Z" fill={pink} />
      <path d="M90 36 Q112 14 132 3 Q130 26 104 50 Z" fill={fur} stroke={INK} strokeWidth="3" strokeLinejoin="round" />
      <path d="M94 37 Q110 21 125 12 Q123 28 104 45 Z" fill={pink} />
      {/* head with cheek fluff */}
      <path d="M56 46 Q55 28 78 26 Q101 28 100 46 L104 50 L99 52 L100 56 Q92 64 78 64 Q64 64 56 56 L57 52 L52 50 Z" fill={fur} stroke={INK} strokeWidth="3" strokeLinejoin="round" />
      <path d="M64 52 Q70 46 78 50 Q86 46 92 52 Q88 61 78 61 Q68 61 64 52 Z" fill={cream} />
      {/* big eyes with lashes */}
      {[68, 88].map((x, i) => (
        <g key={x}>
          <ellipse cx={x} cy="44" rx="4.6" ry="5.6" fill={INK} />
          <circle cx={x + 1.4} cy="42" r="1.8" fill="#fff" />
          <circle cx={x - 1.4} cy="46.5" r=".9" fill="#fff" />
          <path d={i ? `M${x + 4} 40.5 L${x + 7} 38.5` : `M${x - 4} 40.5 L${x - 7} 38.5`} stroke={INK} strokeWidth="1.8" strokeLinecap="round" />
        </g>
      ))}
      <ellipse cx="78" cy="51" rx="2.6" ry="1.9" fill={INK} />
      <path d="M74.5 54 Q76.5 56.5 78 54.5 Q79.5 56.5 81.5 54" fill="none" stroke={INK} strokeWidth="1.6" strokeLinecap="round" />
      <ellipse cx="62" cy="52" rx="3.6" ry="2.2" fill={coral} opacity=".45" />
      <ellipse cx="94" cy="52" rx="3.6" ry="2.2" fill={coral} opacity=".45" />
      {/* triangle bow */}
      <path d="M90 26 L90 37 L96.5 31.5 Z M103 26 L103 37 L96.5 31.5 Z" fill={coral} stroke={INK} strokeWidth="2" strokeLinejoin="round" />
      <path d="M96.5 28.5 L99 31.5 L96.5 34.5 L94 31.5 Z" fill={gold} stroke={INK} strokeWidth="1.5" strokeLinejoin="round" />
    </svg>
  );
}
