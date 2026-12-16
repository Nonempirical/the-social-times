// A small colourful mark for each magazine (decoration only). Shape, colour and tilt come from its id,
// so a magazine keeps its mark.
const COLORS = ['#ff6b4a', '#dff26b', '#2c4a3e', '#b9a6f5', '#8cc8f0', '#ffa62b']

function star(points, outer, inner) {
  const p = []
  for (let i = 0; i < points * 2; i++) {
    const r = i % 2 ? inner : outer
    const a = (Math.PI * i) / points - Math.PI / 2
    p.push(`${(50 + r * Math.cos(a)).toFixed(1)},${(50 + r * Math.sin(a)).toFixed(1)}`)
  }
  return p.join(' ')
}

const SHAPES = [
  // asterisk
  (c) => <g stroke={c} strokeWidth="13" strokeLinecap="round">{[0, 45, 90, 135].map((r) => <line key={r} x1="50" y1="12" x2="50" y2="88" transform={`rotate(${r} 50 50)`} />)}</g>,
  // splash
  (c) => <path fill={c} d="M52 8c7 0 8 14 15 16s16-9 21-3-6 15-3 22 16 8 14 16-15 5-19 11 2 19-6 21-12-10-19-10-14 13-21 8 1-17-4-22-19-3-20-11 12-11 13-18-9-15-3-20 15 3 20-2 5-18 12-18z" />,
  // sunburst
  (c) => <polygon fill={c} points={star(14, 46, 33)} />,
  // flower
  (c) => <g fill={c}>{[0, 72, 144, 216, 288].map((r) => <ellipse key={r} cx="50" cy="28" rx="15" ry="22" transform={`rotate(${r} 50 50)`} />)}<circle cx="50" cy="50" r="14" /></g>,
  // sparkle
  (c) => <path fill={c} d="M50 4C54 36 64 46 96 50 64 54 54 64 50 96 46 64 36 54 4 50 36 46 46 36 50 4z" />,
]

export default function MagMark({ id, size = 48 }) {
  const n = Math.abs(Number(id) || 0)
  const color = COLORS[(n * 7 + 2) % COLORS.length]
  const shape = SHAPES[(n * 3) % SHAPES.length]
  const tilt = ((n * 37) % 50) - 25
  return (
    <svg className="mag-mark" viewBox="0 0 100 100" width={size} height={size} aria-hidden focusable="false"
      style={{ transform: `rotate(${tilt}deg)` }}>
      {shape(color)}
    </svg>
  )
}
