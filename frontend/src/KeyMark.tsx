import { themeColor } from "./themes";

/** Dark or white, whichever is easier to read on a colour (#rrggbb). */
function inkOn(color: string): string {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
  return 0.299 * r + 0.587 * g + 0.114 * b > 140 ? "#0c1b2a" : "#fff";
}

interface Props {
  x0: number;
  x1: number;
  y0: number;
  y1: number;
  name: string;
  /** Width of the whole picture, in the same units. */
  width: number;
  color?: string;
}

/** A key of the keyboard in the video, lit up, with the name of its note. */
export default function KeyMark({ x0, x1, y0, y1, name, width, color = themeColor("--accent", "#5ce0d2") }: Props) {
  return (
    <g className="key-mark">
      <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} fill={color} />
      <text transform={`translate(${(x0 + x1) / 2} ${y1 - 0.006 * width}) rotate(-90)`} fontSize={Math.min(0.019 * width, 0.95 * (x1 - x0))} fill={inkOn(color)}>{name}</text>
    </g>
  );
}
