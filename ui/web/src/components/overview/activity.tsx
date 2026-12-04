/** What a working agent is doing, drawn as a small looping pixel icon plus a badge
 *  for the outside service it is using. All icons are original and sit in a 16x16 box. */
import type { ReactNode } from 'react'
import type { Activity, Worker } from './types'

export const KIND_LABEL: Record<string, string> = {
  email: 'Reading email',
  research: 'Researching',
  write: 'Writing',
  edit: 'Editing',
  thumbnail: 'Making a thumbnail',
  render: 'Rendering',
  record: 'Recording the screen',
  test: 'Testing',
  publish: 'Publishing',
  plan: 'Planning',
  review: 'Reviewing',
  shorts: 'Cutting Shorts',
  work: 'Working',
}

export const SERVICE_NAME: Record<string, string> = {
  proton: 'Proton Mail',
  youtube: 'YouTube',
  github: 'GitHub',
  huggingface: 'Hugging Face',
  comfyui: 'ComfyUI',
  davinci: 'DaVinci Resolve',
  obs: 'Screen recorder',
  web: 'The web',
}

/** The usual job of each agent, used when the server does not say what it is doing. */
const KIND_OF_WORKER: Record<string, string> = {
  manager: 'plan',
  researcher: 'research',
  writer: 'write',
  editor: 'edit',
  motion: 'render',
  thumbnail: 'thumbnail',
  shorts: 'shorts',
  publisher: 'publish',
  workflow_maker: 'test',
  workflow_manager: 'review',
}

const HINTS: [RegExp, string, string][] = [
  [/\b(e-?mail|inbox|mail)\b/i, 'email', 'proton'],
  [/\b(screen ?record|recording)/i, 'record', 'obs'],
  [/\bthumbnail/i, 'thumbnail', ''],
  [/\b(render|export)/i, 'render', ''],
  [/\b(upload|publish)/i, 'publish', 'youtube'],
  [/\b(scan|research|trend|signals?)\b/i, 'research', 'web'],
  [/\b(script|draft|writ)/i, 'write', ''],
  [/\b(test|benchmark)/i, 'test', ''],
]

/** The activity to show for a worker: the server's, else a guess from its task text and role. */
export function activityOf(w: Worker): Activity | null {
  if (!w.busy) return null
  const a = w.activity
  if (a && a.kind) {
    const kind = KIND_LABEL[a.kind] ? a.kind : 'work'
    return { kind, label: a.label || KIND_LABEL[kind], service: a.service || '' }
  }
  for (const [re, kind, service] of HINTS) if (re.test(w.text || '')) return { kind, label: KIND_LABEL[kind], service }
  const kind = KIND_OF_WORKER[w.id] ?? 'work'
  return { kind, label: KIND_LABEL[kind], service: '' }
}

const INK = '#2C2C2A'
const PAPER = '#F1EFE8'

const ICONS: Record<string, ReactNode> = {
  email: (
    <g className="act-hop">
      <rect x={1} y={4} width={14} height={9} fill={PAPER} stroke={INK} strokeWidth={1} />
      <path d="M1.5 4.5 L8 9.5 L14.5 4.5" fill="none" stroke={INK} strokeWidth={1} />
      <rect x={11} y={2} width={4} height={4} fill="#E24B4A" className="act-blink" />
    </g>
  ),
  research: (
    <g className="act-sway">
      <circle cx={7} cy={7} r={4.5} fill="#85B7EB" stroke={INK} strokeWidth={1.4} />
      <rect x={10.2} y={9.6} width={5.5} height={2.2} fill={INK} transform="rotate(45 10.2 9.6)" />
      <rect x={5} y={5} width={2} height={1} fill={PAPER} />
    </g>
  ),
  write: (
    <g>
      <rect x={2} y={2} width={11} height={13} fill={PAPER} stroke={INK} strokeWidth={1} />
      <rect x={4} y={5} width={7} height={1} fill="#888780" />
      <rect x={4} y={8} width={5} height={1} fill="#888780" />
      <g className="act-scribble">
        <path d="M13.5 4 L15.5 6 L9.5 12 L7 12.6 L7.6 10 Z" fill="#EF9F27" stroke={INK} strokeWidth={0.8} />
      </g>
    </g>
  ),
  edit: (
    <g>
      <rect x={1} y={7} width={14} height={8} fill={INK} />
      <rect x={3} y={10} width={10} height={1} fill={PAPER} />
      <rect x={3} y={12} width={6} height={1} fill={PAPER} />
      <g className="act-clap">
        <rect x={1} y={3.5} width={14} height={3} fill={PAPER} stroke={INK} strokeWidth={0.8} />
        <rect x={3} y={3.5} width={2} height={3} fill={INK} />
        <rect x={7} y={3.5} width={2} height={3} fill={INK} />
        <rect x={11} y={3.5} width={2} height={3} fill={INK} />
      </g>
    </g>
  ),
  thumbnail: (
    <g>
      <rect x={1} y={2.5} width={14} height={11} fill="#85B7EB" stroke={INK} strokeWidth={1.4} />
      <path d="M2 13 L6 8 L9 11 L11 9 L14 13 Z" fill="#639922" />
      <rect x={10} y={4.5} width={2.5} height={2.5} fill="#EBD46A" className="act-blink" />
    </g>
  ),
  render: (
    <g>
      <rect x={1} y={3} width={14} height={10} fill={INK} />
      <rect x={2} y={4} width={2} height={2} fill={PAPER} />
      <rect x={2} y={10} width={2} height={2} fill={PAPER} />
      <rect x={12} y={4} width={2} height={2} fill={PAPER} />
      <rect x={12} y={10} width={2} height={2} fill={PAPER} />
      <rect x={5} y={7} width={6} height={2} fill="#5F5E5A" />
      <rect x={5} y={7} width={6} height={2} fill="#5DCAA5" className="act-fill" />
    </g>
  ),
  record: (
    <g>
      <rect x={1} y={2.5} width={14} height={9} fill="#3C3489" stroke={INK} strokeWidth={1} />
      <rect x={6} y={12} width={4} height={1.5} fill={INK} />
      <rect x={4} y={13.5} width={8} height={1} fill={INK} />
      <circle cx={4.5} cy={5.5} r={1.8} fill="#E24B4A" className="act-blink" />
      <rect x={7.5} y={5} width={5} height={1} fill={PAPER} />
    </g>
  ),
  test: (
    <g>
      <path d="M6 2 H10 V6 L14 13.5 H2 L6 6 Z" fill={PAPER} stroke={INK} strokeWidth={1} />
      <path d="M4.6 9.5 H11.4 L13 13 H3 Z" fill="#7F77DD" />
      <rect x={7} y={7} width={1.5} height={1.5} fill="#AFA9EC" className="act-bubble" />
      <rect x={9} y={8} width={1.2} height={1.2} fill="#AFA9EC" className="act-bubble late" />
    </g>
  ),
  publish: (
    <g>
      <rect x={2} y={12.5} width={12} height={2} fill={INK} />
      <g className="act-rise">
        <path d="M8 2 L13 7.5 H9.8 V11.5 H6.2 V7.5 H3 Z" fill="#1D9E75" stroke={INK} strokeWidth={0.8} />
      </g>
    </g>
  ),
  plan: (
    <g>
      <rect x={2.5} y={2.5} width={11} height={12} fill={PAPER} stroke={INK} strokeWidth={1} />
      <rect x={6} y={1} width={4} height={2.5} fill="#BA7517" />
      <rect x={4.5} y={6} width={2} height={2} fill="#5DCAA5" />
      <rect x={7.5} y={6.5} width={4} height={1} fill="#888780" />
      <rect x={4.5} y={10} width={2} height={2} fill="#5DCAA5" className="act-blink" />
      <rect x={7.5} y={10.5} width={4} height={1} fill="#888780" />
    </g>
  ),
  review: (
    <g className="act-sway">
      <path d="M1 8 Q8 1.5 15 8 Q8 14.5 1 8 Z" fill={PAPER} stroke={INK} strokeWidth={1} />
      <circle cx={8} cy={8} r={2.8} fill="#E24B4A" />
      <rect x={7.2} y={7.2} width={1.6} height={1.6} fill={INK} />
    </g>
  ),
  shorts: (
    <g>
      <rect x={4} y={1} width={8} height={14} rx={1} fill={INK} />
      <rect x={5} y={2.5} width={6} height={10} fill="#2AA7B8" />
      <path d="M7 5.5 L10 7.5 L7 9.5 Z" fill={PAPER} className="act-blink" />
    </g>
  ),
  work: (
    <g className="act-spin">
      <path d="M7 1 H9 V3 L10.8 3.8 L12.2 2.4 L13.6 3.8 L12.2 5.2 L13 7 H15 V9 H13 L12.2 10.8 L13.6 12.2 L12.2 13.6 L10.8 12.2 L9 13 V15 H7 V13 L5.2 12.2 L3.8 13.6 L2.4 12.2 L3.8 10.8 L3 9 H1 V7 H3 L3.8 5.2 L2.4 3.8 L3.8 2.4 L5.2 3.8 L7 3 Z" fill="#888780" stroke={INK} strokeWidth={0.7} />
      <circle cx={8} cy={8} r={2} fill={PAPER} />
    </g>
  ),
}

/** Small marks for the outside service in use, in an 8x8 box. Original shapes, not logos. */
const SERVICES: Record<string, ReactNode> = {
  proton: (
    <g>
      <rect x={0} y={0} width={8} height={8} rx={1.5} fill="#6D4AFF" />
      <rect x={1.5} y={2.5} width={5} height={3.5} fill={PAPER} />
      <path d="M1.5 2.5 L4 4.6 L6.5 2.5" fill="none" stroke="#6D4AFF" strokeWidth={0.7} />
    </g>
  ),
  youtube: (
    <g>
      <rect x={0} y={0} width={8} height={8} rx={1.5} fill="#D8362F" />
      <path d="M3 2.3 L6 4 L3 5.7 Z" fill={PAPER} />
    </g>
  ),
  github: (
    <g>
      <rect x={0} y={0} width={8} height={8} rx={1.5} fill={INK} />
      <circle cx={2.5} cy={2.3} r={0.9} fill={PAPER} />
      <circle cx={2.5} cy={5.7} r={0.9} fill={PAPER} />
      <circle cx={5.6} cy={3.4} r={0.9} fill={PAPER} />
      <path d="M2.5 2.3 V5.7 M2.5 4.6 Q5.6 4.6 5.6 3.4" fill="none" stroke={PAPER} strokeWidth={0.6} />
    </g>
  ),
  huggingface: (
    <g>
      <rect x={0} y={0} width={8} height={8} rx={1.5} fill="#F2B90F" />
      <rect x={2} y={2.4} width={1} height={1.2} fill={INK} />
      <rect x={5} y={2.4} width={1} height={1.2} fill={INK} />
      <path d="M2.2 4.8 Q4 6.6 5.8 4.8" fill="none" stroke={INK} strokeWidth={0.7} />
    </g>
  ),
  comfyui: (
    <g>
      <rect x={0} y={0} width={8} height={8} rx={1.5} fill="#2456C9" />
      <rect x={1.2} y={1.5} width={2.2} height={2} fill={PAPER} />
      <rect x={4.6} y={4.5} width={2.2} height={2} fill={PAPER} />
      <path d="M3.4 2.5 H4.4 V5.5 H4.6" fill="none" stroke={PAPER} strokeWidth={0.6} />
    </g>
  ),
  davinci: (
    <g>
      <rect x={0} y={0} width={8} height={8} rx={1.5} fill={INK} />
      <circle cx={4} cy={2.7} r={1.3} fill="#EF9F27" />
      <circle cx={2.6} cy={5.2} r={1.3} fill="#5DCAA5" />
      <circle cx={5.4} cy={5.2} r={1.3} fill="#E24B4A" />
    </g>
  ),
  obs: (
    <g>
      <rect x={0} y={0} width={8} height={8} rx={1.5} fill={INK} />
      <circle cx={4} cy={4} r={2.4} fill="none" stroke={PAPER} strokeWidth={0.7} />
      <circle cx={4} cy={4} r={1.2} fill="#E24B4A" />
    </g>
  ),
  web: (
    <g>
      <rect x={0} y={0} width={8} height={8} rx={1.5} fill="#378ADD" />
      <circle cx={4} cy={4} r={2.6} fill="none" stroke={PAPER} strokeWidth={0.6} />
      <path d="M1.4 4 H6.6 M4 1.4 Q2.4 4 4 6.6 M4 1.4 Q5.6 4 4 6.6" fill="none" stroke={PAPER} strokeWidth={0.5} />
    </g>
  ),
}

/** A speech-bubble style badge with the activity icon, and the service mark on its corner. */
export function ActivityBadge({ activity, x, y, tint }: { activity: Activity; x: number; y: number; tint: string }) {
  const service = SERVICES[activity.service]
  const name = SERVICE_NAME[activity.service]
  return (
    <g transform={`translate(${x} ${y})`}>
      <title>{name ? `${activity.label} · ${name}` : activity.label}</title>
      <rect x={0} y={0} width={30} height={30} rx={6} style={{ fill: 'var(--surface)', stroke: tint }} strokeWidth={1.5} />
      <path d="M6 30 L3 36 L12 30 Z" style={{ fill: 'var(--surface)', stroke: tint }} strokeWidth={1.5} strokeLinejoin="round" />
      <rect x={5} y={28.5} width={8} height={2.2} style={{ fill: 'var(--surface)' }} />
      <g transform="translate(4 4) scale(1.375)">{ICONS[activity.kind] ?? ICONS.work}</g>
      {service && <g transform="translate(20 -7) scale(2)">{service}</g>}
    </g>
  )
}

/** The same icon outside the scene (for lists), as a standalone svg. */
export function ActivityIcon({ activity, size = 18 }: { activity: Activity; size?: number }) {
  return (
    <svg viewBox="0 0 16 16" width={size} height={size} aria-hidden="true" className="shrink-0">
      {ICONS[activity.kind] ?? ICONS.work}
    </svg>
  )
}

export function ServiceMark({ service, size = 14 }: { service: string; size?: number }) {
  if (!SERVICES[service]) return null
  return (
    <svg viewBox="0 0 8 8" width={size} height={size} role="img" aria-label={SERVICE_NAME[service]} className="shrink-0">
      <title>{SERVICE_NAME[service]}</title>
      {SERVICES[service]}
    </svg>
  )
}
