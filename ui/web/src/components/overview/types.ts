/** Shapes returned by GET /api/v1/overview. */

export interface Schedule {
  enabled: boolean
  start: string
  end: string
  days: number[]
  may_wake: boolean
  may_power_off: boolean
}

export interface Specs {
  cores?: number
  load?: number | null
  cpu_util?: number
  ram_gb?: number
  ram_used_gb?: number
  gpu?: string
  vram_gb?: number
  vram_used_gb?: number
  gpu_util?: number
  disk_free_gb?: number
  disk_total_gb?: number
}

export interface Machine {
  id: string
  name: string
  role?: string
  can?: string[]
  online: boolean
  here?: boolean
  seen: number
  doing?: string
  next?: string
  schedule?: Schedule
  form?: 'server' | 'laptop' | 'nas' | 'tower'
  specs?: Specs
  /** The NAS only: the shares it holds. */
  shares?: { name: string; path: string; free_gb: number; total_gb: number; detail: string; on: boolean }[]
  /** What it can do right now, as it reports it itself. */
  ready?: { id: string; label: string; state: 'ready' | 'off' | 'missing'; note: string }[]
  /** What the machine last said about DaVinci Resolve. Absent = it has none (or no node yet). */
  resolve?: { installed: boolean; running: boolean; ready: boolean; claude: boolean; why: string; fresh?: boolean }
}

/** What an agent is doing right now, and which outside service it is using. */
export interface Activity {
  kind: string
  label: string
  service: string
}

export interface Worker {
  id: string
  label: string
  about: string
  home: string
  model: string
  abilities: { text: string; state: 'running' | 'ready' | 'planned' }[]
  active: boolean
  busy: boolean
  text: string
  ts: number
  next: string
  at: string
  since: number
  queued: number
  schedule: string
  next_run: number
  trigger: string
  enabled: boolean
  activity?: Activity | null
}

export interface CalendarEvent {
  id: string
  date: string
  title: string
  kind: string
  history?: { ts: number; at: number; date: string; by: string; evidence: string; applied?: boolean }[]
}

export interface Data {
  machines: Machine[]
  workers: Worker[]
  models: string[]
  calendar: { path: string; events: number; upcoming: CalendarEvent[] }
  edit?: { id: number; job: string; machine: string } | null
}
