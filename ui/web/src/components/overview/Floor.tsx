/** The studio floor: machines along the top with their resources, a work mat under each
 *  where busy agents stand, and a lounge at the bottom where idle agents wait.
 *  Robots are one flat list keyed by agent id, so the same element walks between spots. */
import { useEffect, useRef, useState } from 'react'
import { PixelLaptop, PixelNas, PixelRobot, PixelServer, PixelTower, WORKER_RAMP } from '@/components/PixelArt'
import { ActivityBadge, ActivityIcon, ServiceMark, SERVICE_NAME, activityOf } from './activity'
import { ago } from '@/lib/format'
import type { Activity, Data, Machine, Specs, Worker } from './types'

export const SHORT: Record<string, string> = {
  manager: 'Manager',
  researcher: 'Researcher',
  writer: 'Writer',
  editor: 'Sr. Editor',
  motion: 'Motion',
  thumbnail: 'Thumbnails',
  shorts: 'Shorts',
  publisher: 'Publisher',
  workflow_maker: 'Wf. Maker',
  workflow_manager: 'Wf. Manager',
}

const COL = 320 // room per machine
const SEAT = 92 // room per robot
const MACH_H = 264 // machine, its name, its meters and what it is ready for
const WORK_ROW = 146 // a row of working robots (badge above the head)
const REST_ROW = 112 // a row of waiting robots
/** Where agents wait when they have no work: each team has its own room. */
const ROOMS: { label: string; ids: string[] }[] = [
  { label: 'CONFERENCE ROOM', ids: ['manager'] },
  { label: 'RESEARCH', ids: ['researcher', 'writer'] },
  { label: 'EDITOR DEN', ids: ['editor', 'motion'] },
  { label: 'SOCIAL MEDIA HUB', ids: ['thumbnail', 'shorts', 'publisher'] },
  { label: 'WORKFLOW LAB', ids: ['workflow_maker', 'workflow_manager'] },
]
const ROOM_GAP = 14
const READY_TONE = { ready: 'var(--ok)', off: 'var(--warn)', missing: 'var(--ink-3)' } as const
const GRAY: [string, string, string] = ['#888780', '#444441', '#B4B2A9']
const SPEED = 150 // floor units per second while walking

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s)

/** A long status breaks over two short lines so neighbours do not run into each other. */
function twoLines(s: string): string[] {
  if (s.length <= 14) return [s]
  const mid = s.length / 2
  const cuts = [...s.matchAll(/ /g)].map((m) => m.index ?? 0)
  if (!cuts.length) return [clip(s, 15)]
  const at = cuts.reduce((a, b) => (Math.abs(b - mid) < Math.abs(a - mid) ? b : a))
  return [clip(s.slice(0, at), 15), clip(s.slice(at + 1), 15)]
}

interface Meter {
  label: string
  value: string
  pct?: number
}

/** CPU, memory, GPU, video memory and disk, each with a bar when a live number is known. */
function meters(s: Specs, live: boolean): Meter[] {
  const out: Meter[] = []
  const pct = (v?: number | null) => (live && v != null && isFinite(v) ? Math.max(0, Math.min(100, v)) : undefined)
  if (s.cores) out.push({ label: 'CPU', value: `${s.cores} cores`, pct: pct(s.cpu_util ?? (s.load != null ? (s.load / s.cores) * 100 : undefined)) })
  if (s.ram_gb) out.push({ label: 'RAM', value: s.ram_used_gb != null ? `${s.ram_used_gb}/${s.ram_gb} GB` : `${s.ram_gb} GB`, pct: pct(s.ram_used_gb != null ? (s.ram_used_gb / s.ram_gb) * 100 : undefined) })
  if (s.gpu) out.push({ label: 'GPU', value: live && s.gpu_util != null ? `${s.gpu_util}%` : clip(s.gpu, 16), pct: pct(s.gpu_util) })
  if (s.vram_gb) out.push({ label: 'VRAM', value: `${s.vram_used_gb ?? 0}/${s.vram_gb} GB`, pct: pct(((s.vram_used_gb ?? 0) / s.vram_gb) * 100) })
  if (s.disk_total_gb) out.push({ label: 'Disk', value: `${s.disk_free_gb ?? 0} GB free`, pct: s.disk_free_gb != null ? Math.max(0, Math.min(100, (1 - s.disk_free_gb / s.disk_total_gb) * 100)) : undefined })
  return out
}

/** Can the editor be dropped here? Only where DaVinci Resolve is installed. */
export const canEdit = (m: Machine) => !!m.resolve?.installed

function MachineBlock({ m, cx, working, onOpen }: { m: Machine; cx: number; working: boolean; onOpen: () => void }) {
  const s = m.specs ?? {}
  const line = !m.online
    ? m.seen
      ? `${m.form === 'laptop' ? 'closed' : 'off'} · last seen ${ago(m.seen)}`
      : 'off · not connected yet'
    : m.doing
      ? clip(m.doing, 40)
      : working
        ? 'on · working'
        : 'on · idle'
  const list = meters(s, m.online)
  const MW = 132
  return (
    <g role="button" tabIndex={0} className="cursor-pointer" aria-label={`${m.name}, ${line}`} onClick={onOpen} onKeyDown={(e) => e.key === 'Enter' && onOpen()}>
      <rect x={cx - COL / 2 + 10} y={6} width={COL - 20} height={MACH_H - 8} rx={10} fill="transparent" />
      {m.form === 'laptop' ? (
        <PixelLaptop x={cx - 48} y={22} on={m.online} busy={working} />
      ) : m.form === 'nas' ? (
        <PixelNas x={cx - 48} y={22} on={m.online} busy={working} />
      ) : m.form === 'tower' ? (
        <PixelTower x={cx - 48} y={22} on={m.online} busy={working} />
      ) : (
        <PixelServer x={cx - 48} y={22} on={m.online} busy={working} fans={s.gpu ? 2 : 1} />
      )}
      <text x={cx} y={120} textAnchor="middle" style={{ fill: 'var(--ink)', fontSize: 14, fontWeight: 600 }}>
        {clip(m.name, 30)}
      </text>
      <text x={cx} y={137} textAnchor="middle" style={{ fill: m.online && m.doing ? 'var(--room-violet)' : 'var(--ink-3)', fontSize: 11.5 }}>
        {line}
      </text>
      <g opacity={m.online ? 1 : 0.6}>
        {list.map((mt, k) => {
          const x = cx - MW - 8 + (k % 2) * (MW + 16)
          const y = 150 + Math.floor(k / 2) * 27
          const tone = mt.pct == null ? 'var(--ink-3)' : mt.pct > 90 ? 'var(--danger)' : mt.pct > 70 ? 'var(--warn)' : 'var(--ok)'
          return (
            <g key={mt.label}>
              <title>{`${mt.label}: ${mt.value}${mt.pct != null ? ` (${Math.round(mt.pct)}% in use)` : ''}`}</title>
              <text x={x} y={y + 10} style={{ fill: 'var(--ink-3)', fontSize: 10.5, fontWeight: 600 }}>
                {mt.label}
              </text>
              <text x={x + MW} y={y + 10} textAnchor="end" style={{ fill: 'var(--ink)', fontSize: 10.5 }}>
                {mt.value}
              </text>
              <rect x={x} y={y + 14} width={MW} height={5} rx={2.5} style={{ fill: 'var(--surface-hover)' }} />
              {mt.pct != null && <rect x={x} y={y + 14} width={Math.max(3, (MW * mt.pct) / 100)} height={5} rx={2.5} style={{ fill: tone, transition: 'width 0.6s ease' }} />}
            </g>
          )
        })}
      </g>
      {(() => {
        // What it is ready for, as small pills: green = now, amber = set up but not on, grey = missing.
        const pills = (m.ready ?? []).map((r) => ({ ...r, w: r.label.length * 5.6 + 20 }))
        const total = pills.reduce((a, p) => a + p.w + 5, -5)
        let x = cx - total / 2
        return pills.map((p) => {
          const at = x
          x += p.w + 5
          const tone = READY_TONE[p.state]
          return (
            <g key={p.id} opacity={m.online || p.state !== 'ready' ? 1 : 0.6}>
              <title>{`${p.label}: ${p.state === 'ready' ? 'ready' : p.state === 'off' ? 'not on right now' : 'not set up'}${p.note ? `. ${p.note}` : ''}`}</title>
              <rect x={at} y={238} width={p.w} height={17} rx={8.5} fill={tone} fillOpacity={0.12} stroke={tone} strokeOpacity={0.55} />
              <circle cx={at + 9} cy={246.5} r={3} fill={tone} />
              <text x={at + 16} y={250} style={{ fill: 'var(--ink)', fontSize: 10 }}>
                {p.label}
              </text>
            </g>
          )
        })
      })()}
    </g>
  )
}

/** One agent. It keeps its place in the DOM, so a new x/y makes it walk there. */
function Robot({ w, x, y, activity, status, onOpen, onGrab, lifted }: { w: Worker; x: number; y: number; activity: Activity | null; status: string; onOpen: () => void; onGrab?: (e: React.PointerEvent) => void; lifted?: boolean }) {
  // Remember where we were told to stand; a new spot starts a walk of a fitting length.
  const [pos, setPos] = useState({ x, y, dur: 0, left: false, n: 0 })
  if (pos.x !== x || pos.y !== y) {
    const dist = Math.hypot(x - pos.x, y - pos.y)
    setPos({ x, y, dur: Math.max(0.5, Math.min(5, dist / SPEED)), left: x < pos.x, n: pos.n + 1 })
  }
  const [walking, setWalking] = useState(false)
  useEffect(() => {
    if (!pos.n) return
    setWalking(true)
    const t = setTimeout(() => setWalking(false), pos.dur * 1000 + 80)
    return () => clearTimeout(t)
  }, [pos.n, pos.dur])

  const on = w.active && w.enabled
  const c = on ? (WORKER_RAMP[w.id] ?? GRAY) : GRAY
  const working = !!activity && !walking
  const lines = walking ? ['on the way'] : twoLines(status)
  return (
    <g
      role="button"
      tabIndex={0}
      aria-label={`${w.label}, ${status}`}
      className={`bot-move ${onGrab ? 'cursor-grab' : 'cursor-pointer'}${walking ? ' walking' : ''}`}
      style={{ transform: `translate(${x}px, ${y}px)`, ['--walk' as string]: `${pos.dur}s`, opacity: lifted ? 0.25 : 1, touchAction: onGrab ? 'none' : undefined }}
      onClick={onOpen}
      onPointerDown={onGrab}
      onKeyDown={(e) => e.key === 'Enter' && onOpen()}
    >
      <rect x={-42} y={-6} width={84} height={104} rx={8} fill="transparent" />
      <ellipse cx={-3} cy={61} rx={26} ry={4} fill="#000" opacity={0.12} />
      <g transform={walking && pos.left ? 'translate(-15 0) scale(-1 1)' : undefined}>
        <g className={walking ? 'bot-step' : working ? 'px-bob' : undefined}>
          <g clipPath="url(#bot-upper)">
            <PixelRobot kind={w.id} x={-30} y={0} px={5} active={on} busy={false} />
          </g>
        </g>
        <g shapeRendering="crispEdges" opacity={on ? 1 : 0.55}>
          {[-20, 0].map((lx, k) => (
            <g key={lx} className={walking ? `bot-leg${k ? ' b' : ''}` : undefined}>
              <rect x={lx} y={50} width={10} height={5} fill={c[0]} />
              <rect x={lx} y={55} width={10} height={5} fill={c[1]} />
            </g>
          ))}
        </g>
      </g>
      {working && activity && <ActivityBadge activity={activity} x={12} y={-38} tint={c[0]} />}
      <text x={0} y={76} textAnchor="middle" style={{ fill: on ? 'var(--ink)' : 'var(--ink-3)', fontSize: 11.5, fontWeight: 600 }}>
        {SHORT[w.id] ?? clip(w.label, 14)}
      </text>
      {lines.map((ln, k) => (
        <text key={k} x={0} y={91 + k * 12} textAnchor="middle" style={{ fill: w.busy ? c[0] : 'var(--ink-3)', fontSize: 10.5 }}>
          {ln}
        </text>
      ))}
    </g>
  )
}

export function Floor({ data, onMachine, onWorker, onDropEditor }: { data: Data; onMachine: (id: string) => void; onWorker: (id: string) => void; onDropEditor?: (m: Machine | null) => void }) {
  const { machines, workers } = data
  // Carrying the editor: where the pointer is on the floor, once it has moved far enough to be a drag.
  const svg = useRef<SVGSVGElement>(null)
  const grab = useRef<{ sx: number; sy: number } | null>(null)
  const dragged = useRef(false)
  const [carry, setCarry] = useState<{ x: number; y: number } | null>(null)
  const toFloor = (e: { clientX: number; clientY: number }) => {
    const m = svg.current?.getScreenCTM()
    if (!m) return { x: 0, y: 0 }
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse())
    return { x: p.x, y: p.y }
  }
  const ids = new Set(machines.map((m) => m.id))
  // A busy agent stands at the machine it is working on (else its home); an idle one waits in the lounge.
  const deskOf = (w: Worker) => (!w.busy ? undefined : ids.has(w.at) ? w.at : ids.has(w.home) ? w.home : machines[0]?.id)
  const teams = machines.map((m) => workers.filter((w) => deskOf(w) === m.id))

  const n = Math.max(1, machines.length)
  const width = Math.max(n * COL, workers.length * SEAT + (ROOMS.length - 1) * ROOM_GAP + ROOMS.length * 20 + 20, 760)
  const colW = width / n
  const perDesk = Math.max(1, Math.min(3, Math.floor((colW - 24) / SEAT)))
  const workRows = Math.max(1, ...teams.map((t) => Math.ceil(t.length / perDesk)))
  const matTop = MACH_H + 4
  const matH = workRows * WORK_ROW + 4
  const loungeTop = matTop + matH + 20
  // Rooms side by side, each as wide as its team; an agent nobody placed gets the last room.
  const known = new Set(ROOMS.flatMap((r) => r.ids))
  const rooms = ROOMS.map((r, k) => ({
    label: r.label,
    who: workers.filter((w) => r.ids.includes(w.id) || (k === ROOMS.length - 1 && !known.has(w.id))),
  })).filter((r) => r.who.length)
  const roomW = (n: number) => Math.max(n * SEAT + 20, 128)
  const roomsW = rooms.reduce((a, r) => a + roomW(r.who.length) + ROOM_GAP, -ROOM_GAP)
  const loungeH = 30 + REST_ROW
  const height = loungeTop + loungeH + 10
  let roomX = Math.max(10, (width - roomsW) / 2)
  const placed = rooms.map((r) => {
    const x = roomX
    roomX += roomW(r.who.length) + ROOM_GAP
    return { ...r, x, w: roomW(r.who.length) }
  })

  /** Every agent has its own seat in its room, so nobody shuffles when one leaves. */
  const seat = (i: number) => {
    const w = workers[i]
    const room = placed.find((r) => r.who.includes(w)) ?? placed[placed.length - 1]
    const k = room.who.indexOf(w)
    return { x: room.x + room.w / 2 + (k - (room.who.length - 1) / 2) * SEAT, y: loungeTop + 30 }
  }
  const spot = (w: Worker, i: number) => {
    const mi = machines.findIndex((m) => m.id === deskOf(w))
    if (mi < 0) return seat(i)
    const k = teams[mi].indexOf(w)
    const row = Math.floor(k / perDesk)
    const inRow = Math.min(perDesk, teams[mi].length - row * perDesk)
    return { x: mi * colW + colW / 2 + ((k % perDesk) - (inRow - 1) / 2) * SEAT, y: matTop + 46 + row * WORK_ROW }
  }
  const over = carry && carry.y < loungeTop ? machines[Math.max(0, Math.min(machines.length - 1, Math.floor(carry.x / colW)))] : null
  const move = (e: React.PointerEvent) => {
    if (!grab.current) return
    if (!carry && Math.hypot(e.clientX - grab.current.sx, e.clientY - grab.current.sy) < 6) return
    dragged.current = true
    setCarry(toFloor(e))
  }
  const drop = () => {
    if (carry) onDropEditor?.(over)
    grab.current = null
    setCarry(null)
  }
  const acts = workers.map(activityOf)
  const status = (w: Worker, a: Activity | null) =>
    !w.enabled ? 'switched off' : a ? clip(a.label, 28) : w.busy ? 'working' : w.queued ? `${w.queued} waiting` : w.schedule ? `next ${w.schedule}` : 'on call'
  const busy = workers.map((w, i) => ({ w, a: acts[i] })).filter((r): r is { w: Worker; a: Activity } => !!r.a)

  return (
    <div className="w-full">
      <div className="overflow-x-auto">
        <svg viewBox={`0 0 ${width} ${height}`} width="100%" style={{ minWidth: Math.min(width, 680), maxWidth: width * 1.3, margin: '0 auto', display: 'block' }} role="group" aria-label="Machines and the agents working at them" ref={svg} onPointerMove={move} onPointerUp={drop} onPointerCancel={drop} onPointerLeave={() => { grab.current = null; setCarry(null) }}>
          <defs>
            <clipPath id="bot-upper">
              <rect x={-40} y={-20} width={90} height={70} />
            </clipPath>
            <pattern id="floor-tiles" width={24} height={24} patternUnits="userSpaceOnUse">
              <rect x={0} y={0} width={2} height={2} style={{ fill: 'var(--border)' }} />
            </pattern>
          </defs>
          <rect x={0} y={matTop - 6} width={width} height={height - matTop + 6} rx={12} fill="url(#floor-tiles)" />

          {machines.map((m, i) => {
            const cx = i * colW + colW / 2
            const mw = Math.min(colW - 24, perDesk * SEAT + 16)
            return (
              <g key={m.id}>
                <MachineBlock m={m} cx={cx} working={m.online && (!!m.doing || teams[i].length > 0)} onOpen={() => onMachine(m.id)} />
                <rect x={cx - mw / 2} y={matTop} width={mw} height={matH} rx={10} style={{ fill: 'var(--surface-2)', stroke: teams[i].length ? 'var(--border-strong)' : 'var(--border)' }} strokeWidth={1} />
                <rect x={cx - 1} y={MACH_H - 4} width={2} height={8} style={{ fill: 'var(--border-strong)' }} />
                {teams[i].length === 0 && !carry && (
                  <text x={cx} y={matTop + matH / 2 + 4} textAnchor="middle" style={{ fill: 'var(--ink-3)', fontSize: 11 }}>
                    {m.online ? 'nobody working here' : 'switched off'}
                  </text>
                )}
                {carry &&
                  (canEdit(m) ? (
                    <g pointerEvents="none">
                      <rect x={cx - colW / 2 + 8} y={4} width={colW - 16} height={matTop + matH - 2} rx={12} fill={over === m ? 'var(--accent)' : 'none'} fillOpacity={0.1} stroke="var(--accent)" strokeWidth={over === m ? 2.5 : 1.5} strokeDasharray="7 5" />
                      <text x={cx} y={matTop + matH / 2 + 4} textAnchor="middle" style={{ fill: 'var(--accent)', fontSize: 12, fontWeight: 600 }}>
                        {over === m ? 'let go to edit here' : !m.online ? 'DaVinci · off right now' : m.resolve?.ready ? 'DaVinci ready' : 'DaVinci · bridge off'}
                      </text>
                    </g>
                  ) : (
                    <g pointerEvents="none">
                      <rect x={cx - colW / 2 + 2} y={0} width={colW - 4} height={matTop + matH + 4} rx={12} fill="#000" opacity={0.62} />
                      <text x={cx} y={matTop + matH / 2 + 4} textAnchor="middle" style={{ fill: '#fff', fontSize: 12, fontWeight: 600 }}>
                        no DaVinci
                      </text>
                    </g>
                  ))}
              </g>
            )
          })}

          {placed.map((r) => (
            <g key={r.label}>
              <rect x={r.x} y={loungeTop} width={r.w} height={loungeH} rx={12} style={{ fill: 'var(--surface-2)', stroke: 'var(--border)' }} strokeWidth={1} strokeDasharray="5 5" />
              <text x={r.x + r.w / 2} y={loungeTop + 17} textAnchor="middle" style={{ fill: 'var(--ink-3)', fontSize: 10, fontWeight: 600, letterSpacing: '0.06em' }}>
                {r.label}
              </text>
            </g>
          ))}
          {workers.map((w, i) => {
            const s = seat(i)
            return <ellipse key={w.id} cx={s.x - 3} cy={s.y + 61} rx={28} ry={5} style={{ fill: 'var(--border)' }} opacity={0.7} />
          })}

          {workers.map((w, i) => {
            const p = spot(w, i)
            const mine = w.id === 'editor' && !!onDropEditor
            return (
              <Robot
                key={w.id}
                w={w}
                x={p.x}
                y={p.y}
                activity={acts[i]}
                status={mine && !w.busy ? 'drag me to a computer' : status(w, acts[i])}
                lifted={mine && !!carry}
                onOpen={() => {
                  // Letting go after a drag also fires a click: that one must not open the drawer.
                  if (dragged.current) dragged.current = false
                  else onWorker(w.id)
                }}
                onGrab={mine ? (e) => { dragged.current = false; grab.current = { sx: e.clientX, sy: e.clientY } } : undefined}
              />
            )
          })}
          {carry && (
            <g pointerEvents="none" transform={`translate(${carry.x}, ${carry.y - 30})`}>
              <ellipse cx={-3} cy={64} rx={26} ry={4} fill="#000" opacity={0.2} />
              <g className="px-bob">
                <PixelRobot kind="editor" x={-30} y={0} px={5} active busy={false} />
              </g>
            </g>
          )}
        </svg>
      </div>

      <ul className="mt-3 flex flex-wrap justify-center gap-x-5 gap-y-1.5 px-2 text-[12.5px] text-ink-2" aria-label="Working right now">
        {busy.length === 0 && <li className="text-ink-3">Nobody is working right now.</li>}
        {busy.map(({ w, a }) => (
          <li key={w.id}>
            <button className="flex items-center gap-1.5 hover:text-ink" onClick={() => onWorker(w.id)}>
              <ActivityIcon activity={a} />
              <span className="font-semibold text-ink">{SHORT[w.id] ?? w.label}</span>
              <span>{a.label}</span>
              {a.service && SERVICE_NAME[a.service] && (
                <>
                  <ServiceMark service={a.service} />
                  <span className="text-ink-3">{SERVICE_NAME[a.service]}</span>
                </>
              )}
              <span className="text-ink-3">· at {machines.find((m) => m.id === deskOf(w))?.name ?? 'the lounge'}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
