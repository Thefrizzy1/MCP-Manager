/** Pixel-art workers and machines for the Overview. Everything is plain SVG rects. */

import { memo } from 'react'

const BASE = [
  '....DD........', '....DD........', '..BBBBBB......', '..BEBBEB......', '..BBBBBB......', '..BDDDDB......',
  '..BBBBBB......', '.BBBBBBBB.....', '.BBBDDBBB.....', '.BBBBBBBB.....', '..BB..BB......', '..DD..DD......',
]
/** What each worker holds: [row, column, pixels]. */
const PROPS: Record<string, [number, number, string][]> = {
  researcher: [[3, 2, 'DEDDED'], [6, 9, 'TTTT'], [7, 9, 'EEEE'], [8, 9, 'TTTT'], [9, 9, 'DDDD']], // glasses, books
  workflow_maker: [[5, 9, 'TTTTT'], [6, 9, 'TEEET'], [7, 9, 'TEEET'], [8, 9, 'TTTTT'], [9, 8, 'DDDDDD']], // laptop
  editor: [[5, 9, 'TETET'], [6, 9, 'ETETE'], [7, 9, 'TTTTT'], [8, 9, 'TTTTT']], // clapperboard
  manager: [[4, 10, 'DD'], [5, 9, 'TTTT'], [6, 9, 'TEET'], [7, 9, 'TTTT'], [8, 9, 'TEET'], [9, 9, 'TTTT']], // clipboard
  workflow_manager: [[4, 9, 'T.T'], [5, 9, 'TTT'], [6, 10, 'T'], [7, 10, 'T'], [8, 10, 'T'], [9, 10, 'D']], // wrench
  writer: [[4, 12, 'D'], [5, 11, 'T'], [6, 10, 'T'], [7, 9, 'EEEE'], [8, 9, 'EDDE'], [9, 9, 'EEEE']], // pen over paper
  motion: [[4, 11, 'T'], [5, 10, 'TTT'], [6, 9, 'TTTTT'], [7, 10, 'TTT'], [8, 11, 'T'], [9, 11, 'D']], // star on a wand
  thumbnail: [[5, 9, 'DDDDD'], [6, 9, 'DTTED'], [7, 9, 'DTETD'], [8, 9, 'DETTD'], [9, 9, 'DDDDD']], // picture frame
  shorts: [[4, 10, 'DDD'], [5, 10, 'DTD'], [6, 10, 'DED'], [7, 10, 'DTD'], [8, 10, 'DTD'], [9, 10, 'DDD']], // phone, upright
  publisher: [[5, 11, 'TT'], [6, 9, 'TTTT'], [7, 9, 'TTTT'], [8, 11, 'TT'], [6, 13, 'E'], [7, 13, 'E']], // megaphone
  director: [[1, 1, 'DDDDDDDD'], [0, 2, 'DDDDDD'], [5, 9, 'DDDD'], [6, 9, 'DTTDE'], [7, 9, 'DTTDE'], [8, 9, 'DDDD'], [9, 10, 'D.D']], // cap, camera on a stand
}
/** body, dark, light tint per worker */
export const WORKER_RAMP: Record<string, [string, string, string]> = {
  researcher: ['#378ADD', '#0C447C', '#85B7EB'],
  workflow_maker: ['#7F77DD', '#3C3489', '#AFA9EC'],
  editor: ['#D85A30', '#712B13', '#F0997B'],
  manager: ['#BA7517', '#633806', '#EF9F27'],
  workflow_manager: ['#E24B4A', '#791F1F', '#F09595'],
  writer: ['#639922', '#27500A', '#97C459'],
  motion: ['#D4537E', '#72243E', '#ED93B1'],
  thumbnail: ['#C9A227', '#6B5410', '#EBD46A'],
  shorts: ['#2AA7B8', '#0E4F58', '#7FD3DE'],
  publisher: ['#1D9E75', '#085041', '#5DCAA5'],
  director: ['#8A6FD1', '#3F2E7A', '#C3B3F0'],
}
const GRAY: [string, string, string] = ['#888780', '#444441', '#B4B2A9']

export const PixelRobot = memo(function PixelRobot({ kind, x, y, px, active, busy }: { kind: string; x: number; y: number; px: number; active: boolean; busy: boolean }) {
  const c = active ? (WORKER_RAMP[kind] ?? GRAY) : GRAY
  const rows = BASE.map((r) => r.split(''))
  for (const [row, col, str] of PROPS[kind] ?? []) str.split('').forEach((ch, k) => ch !== '.' && (rows[row][col + k] = ch))
  return (
    <g shapeRendering="crispEdges" opacity={active ? 1 : 0.55} className={busy ? 'px-bob' : undefined}>
      {rows.flatMap((r, ry) =>
        r.map((ch, rx) =>
          ch === '.' ? null : (
            <rect key={`${rx}-${ry}`} x={x + rx * px} y={y + ry * px} width={px} height={px}
              fill={ch === 'B' ? c[0] : ch === 'D' ? c[1] : ch === 'T' ? c[2] : '#F1EFE8'} />
          ),
        ),
      )}
    </g>
  )
})

const SERVER = [
  'DDDDDDDDDDDDDDDD', 'DBBBBBBBBBBBBBBD', 'DBLBLBBBBBBBBBBD', 'DBBBBBBBBBBBBBBD', 'DBSSSSSBBBBBBBBD', 'DBBBBBBBBBBBBBBD',
  'DBSSSSSBBBBBBBBD', 'DBBBBBBBBBBBBBBD', 'DBSSSSSBBLBLBLBD', 'DBBBBBBBBBBBBBBD', 'DDDDDDDDDDDDDDDD', '.DD..........DD.',
]

/** A little rack unit. On: LEDs blink and the fans turn (faster while working).
 *  Off: grey, still, with dust on top and a cobweb in the corner. */
export const PixelServer = memo(function PixelServer({ x, y, on, busy, fans }: { x: number; y: number; on: boolean; busy: boolean; fans: number }) {
  const s = 6
  return (
    <g shapeRendering="crispEdges" opacity={on ? 1 : 0.6}>
      {SERVER.flatMap((row, ry) =>
        row.split('').map((ch, rx) => {
          if (ch === '.') return null
          const fill = ch === 'D' ? '#444441' : ch === 'S' ? '#5F5E5A' : ch === 'L' ? (on ? '#5DCAA5' : '#5F5E5A') : on ? '#888780' : '#B4B2A9'
          return (
            <rect key={`${rx}-${ry}`} x={x + rx * s} y={y + ry * s} width={s} height={s} fill={fill}
              className={ch === 'L' && on ? 'px-led on' : undefined} style={ch === 'L' && on ? { animationDelay: `${rx * 0.13}s` } : undefined} />
          )
        }),
      )}
      {Array.from({ length: fans }, (_, i) => {
        const fx = x + 78 - i * 26
        const fy = y + 30
        return (
          <g key={i} shapeRendering="auto">
            <circle cx={fx} cy={fy} r={11} fill="#444441" />
            <g className={`px-fan${on ? (busy ? ' busy' : ' on') : ''}`}>
              {[20, 110].map((a) => (
                <rect key={a} x={fx - 9} y={fy - 2} width={18} height={4} fill={on ? '#85B7EB' : '#888780'} transform={`rotate(${a} ${fx} ${fy})`} />
              ))}
            </g>
          </g>
        )
      })}
      {!on && (
        <g shapeRendering="auto">
          {[[6, -4], [30, -4], [52, -4], [70, -4], [18, 8], [60, 20], [84, 44]].map(([dx, dy]) => (
            <rect key={`${dx}-${dy}`} x={x + dx} y={y + dy} width={4} height={4} fill="#D3D1C7" />
          ))}
          <path
            d={`M${x} ${y} l-16 -4 M${x} ${y} l-4 -16 M${x} ${y} l-13 -13 M${x - 10} ${y - 2} q-1 -7 7 -9 M${x - 6} ${y - 1} q0 -4 4 -5`}
            fill="none" stroke="#B4B2A9" strokeWidth={1}
          />
        </g>
      )}
    </g>
  )
})

const LAPTOP_OPEN = [
  '..DDDDDDDDDDDD..', '..DSSSSSSSSSSD..', '..DSSSSSSSSSSD..', '..DSSSSSSSSSSD..', '..DSSSSSSSSSSD..', '..DSSSSSSSSSSD..',
  '..DSSSSSSSSSSD..', '..DDDDDDDDDDDD..', '.BBBBBBBBBBBBBB.', 'BBKKKKKKKKKKKKBB', 'BBBBBBTTTTBBBBBB', 'DDDDDDDDDDDDDDDD',
]
const LAPTOP_CLOSED = [
  '................', '................', '................', '................', '................', '................',
  '................', '................', '................', '.DDDDDDDDDDDDDD.', 'BBBBBBBBBBBBBBBB', 'DDDDDDDDDDDDDDDD',
]

/** A laptop: lid open with a lit screen when it is on, lid shut when it is off. */
export const PixelLaptop = memo(function PixelLaptop({ x, y, on, busy }: { x: number; y: number; on: boolean; busy: boolean }) {
  const s = 6
  const rows = on ? LAPTOP_OPEN : LAPTOP_CLOSED
  return (
    <g shapeRendering="crispEdges" opacity={on ? 1 : 0.6}>
      {rows.flatMap((row, ry) =>
        row.split('').map((ch, rx) => {
          if (ch === '.') return null
          const fill =
            ch === 'D' ? '#444441' : ch === 'S' ? (busy ? '#AFA9EC' : '#85B7EB') : ch === 'K' ? '#5F5E5A' : ch === 'T' ? '#B4B2A9' : on ? '#888780' : '#B4B2A9'
          return (
            <rect key={`${rx}-${ry}`} x={x + rx * s} y={y + ry * s} width={s} height={s} fill={fill}
              className={ch === 'S' && busy && (rx + ry) % 3 === 0 ? 'px-led on' : undefined} />
          )
        }),
      )}
      {on && (
        <g>
          {[[4, 2, 5], [4, 4, 7], [4, 6, 4]].map(([cx, cy, w]) => (
            <rect key={cy} x={x + cx * s} y={y + cy * s + 1} width={w * s} height={3} fill="#F1EFE8" opacity={0.85} />
          ))}
        </g>
      )}
    </g>
  )
})

type BoxProps = { x: number; y: number; on: boolean; busy: boolean }
const CASE = '#444441'
const PANEL = '#5F5E5A'

/** A NAS: four drive bays side by side, each with its own activity light. */
export const PixelNas = memo(function PixelNas({ x, y, on, busy }: BoxProps) {
  return (
    <g shapeRendering="crispEdges" opacity={on ? 1 : 0.6}>
      <rect x={x + 6} y={y + 6} width={84} height={60} fill={CASE} />
      <rect x={x + 6} y={y + 66} width={84} height={6} fill="#2C2C2A" />
      {[0, 1, 2, 3].map((i) => {
        const bx = x + 12 + i * 19
        return (
          <g key={i}>
            <rect x={bx} y={y + 12} width={15} height={42} fill={PANEL} />
            {[18, 24, 30, 36].map((dy) => (
              <rect key={dy} x={bx + 3} y={y + dy} width={9} height={3} fill={CASE} />
            ))}
            <rect x={bx + 3} y={y + 45} width={9} height={3} fill={on ? '#888780' : '#B4B2A9'} />
            <rect x={bx + 6} y={y + 57} width={3} height={3} fill={on ? '#5DCAA5' : PANEL}
              className={on ? 'px-led on' : undefined} style={on ? { animationDelay: `${i * (busy ? 0.11 : 0.37)}s` } : undefined} />
          </g>
        )
      })}
    </g>
  )
})

/** A tower PC: tall case, glass side with a lit fan and graphics card, power light. */
export const PixelTower = memo(function PixelTower({ x, y, on, busy }: BoxProps) {
  const fx = x + 54
  const fy = y + 24
  return (
    <g shapeRendering="crispEdges" opacity={on ? 1 : 0.6}>
      <rect x={x + 24} y={y} width={48} height={72} fill={CASE} />
      <rect x={x + 24} y={y + 72} width={12} height={3} fill="#2C2C2A" />
      <rect x={x + 60} y={y + 72} width={12} height={3} fill="#2C2C2A" />
      {/* front strip: power light and ports */}
      <rect x={x + 27} y={y + 6} width={6} height={60} fill={PANEL} />
      <rect x={x + 28.5} y={y + 9} width={3} height={3} fill={on ? '#5DCAA5' : CASE} className={on ? 'px-led on' : undefined} />
      <rect x={x + 28.5} y={y + 18} width={3} height={6} fill={CASE} />
      {/* glass side */}
      <rect x={x + 36} y={y + 6} width={33} height={60} fill={on ? '#1E2A3A' : '#2C2C2A'} />
      <g shapeRendering="auto">
        <circle cx={fx} cy={fy} r={11} fill={CASE} />
        <g className={`px-fan${on ? (busy ? ' busy' : ' on') : ''}`}>
          {[20, 110].map((a) => (
            <rect key={a} x={fx - 9} y={fy - 2} width={18} height={4} fill={on ? '#85B7EB' : '#888780'} transform={`rotate(${a} ${fx} ${fy})`} />
          ))}
        </g>
      </g>
      {/* graphics card */}
      <rect x={x + 39} y={y + 42} width={27} height={9} fill={PANEL} />
      <rect x={x + 39} y={y + 51} width={27} height={3} fill={on ? (busy ? '#EF9F27' : '#5DCAA5') : CASE} className={on && busy ? 'px-led on' : undefined} />
      <rect x={x + 39} y={y + 60} width={27} height={3} fill={PANEL} />
    </g>
  )
})
