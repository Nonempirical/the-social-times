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

function wave(lobes, radius, depth) {
  const p = []
  for (let i = 0; i < 168; i++) {
    const a = (2 * Math.PI * i) / 168 - Math.PI / 2
    const r = radius + depth * Math.cos(lobes * (a + Math.PI / 2))
    p.push(`${(50 + r * Math.cos(a)).toFixed(1)},${(50 + r * Math.sin(a)).toFixed(1)}`)
  }
  return p.join(' ')
}

const SHAPES = [
  // asterisk
  (c) => <g stroke={c} strokeWidth="13" strokeLinecap="round">{[0, 45, 90, 135].map((r) => <line key={r} x1="50" y1="12" x2="50" y2="88" transform={`rotate(${r} 50 50)`} />)}</g>,
  // splash: seven even, rounded lobes
  (c) => <polygon fill={c} points={wave(7, 39, 8)} />,
  // sunburst
  (c) => <polygon fill={c} points={star(14, 46, 33)} />,
  // flower
  (c) => <g fill={c}>{[0, 72, 144, 216, 288].map((r) => <ellipse key={r} cx="50" cy="28" rx="15" ry="22" transform={`rotate(${r} 50 50)`} />)}<circle cx="50" cy="50" r="14" /></g>,
  // sparkle
  (c) => <path fill={c} d="M50 4C54 36 64 46 96 50 64 54 54 64 50 96 46 64 36 54 4 50 36 46 46 36 50 4z" />,
]

// A magazine's colour, shared by its mark and its spines in the archive.
export const magColor = (id) => COLORS[(Math.abs(Number(id) || 0) * 7 + 2) % COLORS.length]
// Text that stays readable on that colour.
export const magInk = (id) => (['#2c4a3e'].includes(magColor(id)) ? '#f4f1eb' : '#111')

export default function MagMark({ id, size = 48 }) {
  const n = Math.abs(Number(id) || 0)
  const color = magColor(id)
  const shape = SHAPES[(n * 3) % SHAPES.length]
  const tilt = ((n * 37) % 50) - 25
  return (
    <svg className="mag-mark" viewBox="0 0 100 100" width={size} height={size} aria-hidden focusable="false"
      style={{ transform: `rotate(${tilt}deg)` }}>
      {shape(color)}
    </svg>
  )
}
