import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Camera, Check, ChevronDown, ChevronLeft, ChevronRight, Circle, FolderOpen, FolderPlus, Mic, MonitorPlay, Pause, Play, RotateCcw, SkipBack, SkipForward, Square, Upload } from 'lucide-react'
import { api } from '@/lib/api'
import { PageHead } from '@/components/PageHead'
import { Figure } from '@/components/Figure'
import { Button } from '@/components/ui/Button'
import { useToast } from '@/components/ui/Toast'
import { cn } from '@/lib/cn'

interface Job {
  id: string
  title: string
  archived: boolean
}
interface Screen {
  on: boolean
  source?: string
  title?: string
  playing?: boolean
  percent?: number
  ratio?: number
  part?: string
  speed?: number
  mark?: number
}
interface Script {
  file?: string
  title?: string
  sections: { title: string; text: string }[]
}
interface ScriptFile {
  name: string
  source: string
  likely?: boolean
}
interface Take {
  id: string
  video: string
  state: string
  progress?: number
  note?: string
  seconds?: number
  done: { file: string; words?: string }[]
}
interface Station {
  machine: string
  on: boolean
  recording?: boolean
  seconds?: number
  video?: string
  mic?: string
  mics?: string[]
  level?: number[]
  notes?: string[]
  share?: boolean
  camera?: { state: string; model: string; why: string; picture: string; cable?: boolean; feed?: string }
  takes?: Take[]
  frame?: string
  /** The camera was started by Record and is rolling. */
  rolling?: boolean
  /** Why Record cannot be pressed right now ('' = it can). */
  blocked?: string
  steps?: Record<string, boolean>
}
const STEP: [string, string, string][] = [
  ['camera', 'Camera', 'Record starts and stops the camera through EOS Utility'],
  ['fetch', 'Fetch clip', 'Take the clip from the camera into the folder'],
  ['sync', 'Sync audio', 'Line the microphone up with the clip, as one file'],
  ['words', 'Transcript', 'Write what was said, timed, next to the recording'],
]

function jobFromHash(): string {
  return new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('job') ?? ''
}
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`
const TAKE: Record<string, string> = { recording: 'recording', waiting: 'waiting for the clip', importing: 'copying the clip', syncing: 'lining up the sound', delivering: 'to the folder', transcribing: 'writing the transcript', done: 'in the folder' }

/** The folder button: the open video folders on the NAS, and a way to make a new one. */
function FolderPicker({ jobs, job, open, setOpen, onPick }: { jobs: Job[]; job: string; open: boolean; setOpen: (o: boolean) => void; onPick: (id: string) => void }) {
  const [name, setName] = useState('')
  const toast = useToast()
  const qc = useQueryClient()
  const cur = jobs.find((j) => j.id === job)
  async function make() {
    try {
      const r = await api.post<{ job: string }>('/api/v1/film/folder', { title: name.trim() })
      setName('')
      await qc.invalidateQueries({ queryKey: ['jobs'] })
      onPick(r.job)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    }
  }
  return (
    <div className="relative">
      <Button size="sm" variant={job ? 'default' : 'primary'} onClick={() => setOpen(!open)} aria-expanded={open}>
        <FolderOpen size={13} /> <span className="max-w-[180px] truncate">{cur ? cur.title : 'Choose a folder'}</span> <ChevronDown size={12} />
      </Button>
      {open && (
        <>
          <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} />
          <div className="absolute right-0 top-9 z-40 w-[360px] rounded-[var(--radius)] border border-border-strong bg-surface p-2 shadow-lg">
            <div className="px-2 pb-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-ink-3">Open jobs on the NAS</div>
            <div className="max-h-[320px] overflow-y-auto">
              {jobs.map((j) => (
                <button key={j.id} onClick={() => onPick(j.id)} className={cn('flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2 py-1.5 text-left text-[13px]', j.id === job ? 'bg-accent-weak text-ink' : 'text-ink-2 hover:bg-surface-hover')}>
                  <FolderOpen size={13} className="shrink-0 text-ink-3" />
                  <span className="min-w-0 flex-1 truncate">{j.title}</span>
                  <span className="shrink-0 text-[11px] text-ink-3">{j.id.slice(0, 8).replace(/(\d{4})(\d\d)(\d\d)/, '$3.$2.')}</span>
                </button>
              ))}
              {jobs.length === 0 && <p className="px-2 py-3 text-[12.5px] text-ink-3">No open folders found.</p>}
            </div>
            <form className="mt-2 flex gap-1.5 border-t border-border pt-2" onSubmit={(e) => { e.preventDefault(); if (name.trim().length > 1) void make() }}>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="New folder: the video's working title" aria-label="Name of a new folder" className="h-8 min-w-0 flex-1 rounded-[var(--radius-sm)] border border-border-strong bg-surface px-2 text-[13px] text-ink" />
              <Button size="sm" type="submit" disabled={name.trim().length < 2}><FolderPlus size={13} /> Add</Button>
            </form>
          </div>
        </>
      )}
    </div>
  )
}

/** What the tablet shows, small. It follows the tablet; drag or scroll it and the tablet follows you. */
function Mirror({ script, screen, onSeek }: { script: Script; screen: Screen; onSeek: (to: number) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const hands = useRef(0) // until when the text is in the user's hands, so the tablet's reports do not fight them
  const sent = useRef(0)
  const mark = screen.mark ?? 0.33
  useEffect(() => {
    const el = box.current
    if (!el || Date.now() < hands.current) return
    el.scrollTo({ top: (screen.ratio ?? 0) * (el.scrollHeight - el.clientHeight), behavior: screen.playing ? 'smooth' : 'auto' })
  }, [screen.ratio, screen.playing, script])
  const moved = () => {
    const el = box.current
    if (!el || Date.now() >= hands.current) return
    hands.current = Date.now() + 900
    if (Date.now() - sent.current < 120) return
    sent.current = Date.now()
    onSeek(Math.min(1, Math.max(0, el.scrollTop / Math.max(1, el.scrollHeight - el.clientHeight))))
  }
  const take = () => { hands.current = Date.now() + 900 }
  return (
    <aside className="relative w-[300px] shrink-0 border-l border-border bg-black text-white">
      <div className="absolute inset-x-0 top-0 z-10 flex items-center gap-1.5 bg-black/80 px-3 py-1.5 text-[11px] text-white/60">
        <span className={cn('h-1.5 w-1.5 rounded-full', screen.playing ? 'bg-ok' : 'bg-white/40')} /> On the tablet · drag to move it
      </div>
      <div ref={box} onWheel={take} onPointerDown={take} onTouchStart={take} onScroll={moved} className="prompter-scroll absolute inset-0 cursor-grab overflow-y-auto px-4" >
        <div style={{ paddingTop: `calc(${mark * 100}% + 60px)`, paddingBottom: '120%' }}>
          {script.sections.map((s, i) => (
            <section key={i} className="text-[17px] font-semibold leading-[1.35]">
              {s.title && <div className="mb-0.5 text-[10px] text-sky-300">{s.title}</div>}
              {s.text.split('\n').map((line, n) => (line.trim() ? <div key={n}>{line}</div> : <div key={n} className="h-2.5" />))}
              <div className="h-4" />
            </section>
          ))}
        </div>
      </div>
      <div className="pointer-events-none absolute left-0 z-10 text-[13px] leading-none text-red-500" style={{ top: `${mark * 100}%` }}>▶</div>
    </aside>
  )
}

/** An exported take: one small ticked line with where it went. A click shows what can still be done with it. */
function TakeDone({ t, press }: { t: Take; press: (cmd: string, value?: string) => void }) {
  const [open, setOpen] = useState(false)
  const parts = (t.done[0]?.file ?? '').split('/')
  return (
    <div className="flex basis-full items-center gap-2 text-[12px]">
      <button className="flex min-w-0 items-center gap-2 text-left hover:text-ink" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Check size={13} className="shrink-0 text-ok" />
        <span className="text-ink">{t.id.slice(11, 16).replace('-', ':')}</span>
        <span className="truncate">{parts.slice(-3, -2)[0] || t.video}</span>
        <span className="truncate text-ink-3">{parts.slice(-1)[0]}</span>
      </button>
      {open && (
        <>
          <button className="text-accent hover:underline" onClick={() => press('again', t.id)}>Export again</button>
          <button className="text-danger hover:underline" onClick={() => window.confirm('Delete this take and its exported video from the folder? It cannot be brought back.') && press('forget', t.id)}>Delete take</button>
        </>
      )}
    </div>
  )
}

/** Camera, microphone and the record button of the film station (the Plutus node on the Mac). */
function StationBar({ st, job, press }: { st: Station; job: string; press: (cmd: string, value?: string) => void }) {
  const cam = st.camera
  const camOn = !!cam && (cam.cable || cam.state !== 'closed' || !!cam.feed)
  const loud = st.level?.[0] ?? -120
  const width = Math.max(0, Math.min(100, ((loud + 60) / 60) * 100))
  const wrong = !!job && !!st.video && st.video !== job
  return (
    <div className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-2 text-[12.5px] text-ink-2">
      <button onClick={() => press('camera')} title={cam?.why || 'Show the camera on the Mac'} className="flex items-center gap-2">
        {st.frame ? <img src={`data:image/jpeg;base64,${st.frame}`} alt="What the camera sees" className="h-[54px] rounded-[4px] border border-border" /> : <Camera size={15} className={camOn ? 'text-ok' : 'text-ink-3'} />}
        <span className="text-left leading-tight">
          <span className="flex items-center gap-1.5 font-semibold text-ink"><span className={cn('h-2 w-2 rounded-full', camOn ? 'bg-ok' : 'bg-danger')} />{camOn ? cam?.model || 'Camera connected' : 'Camera not connected'}</span>
          <span className={cn('text-[11px]', st.recording && st.steps?.camera !== false && !st.rolling ? 'font-semibold text-danger' : st.rolling ? 'font-semibold text-ok' : 'text-ink-3')}>
            {st.rolling ? '● rolling' : st.recording && st.steps?.camera !== false ? 'NOT rolling: press record on the camera' : !camOn ? 'plug it in and switch it on' : st.steps?.camera === false ? 'you start it by hand' : cam?.state === 'ready' ? 'starts with Record' : 'Record opens EOS Utility and starts it'}
          </span>
        </span>
      </button>
      <label className="flex items-center gap-1.5">
        <Mic size={14} className={st.mic ? 'text-ok' : 'text-danger'} />
        <select aria-label="Microphone" value={st.mic ?? ''} onChange={(e) => press('mic', e.target.value)} className="h-8 max-w-[190px] rounded-[var(--radius-sm)] border border-border-strong bg-surface px-1.5 text-[12.5px] text-ink">
          {!st.mic && <option value="">Choose a microphone</option>}
          {[...new Set([st.mic, ...(st.mics ?? [])].filter(Boolean))].map((m) => <option key={m}>{m}</option>)}
        </select>
        <span className="h-2 w-[90px] overflow-hidden rounded-full bg-surface-hover" title="Level, updated about once a second here. The window on the Mac shows it live.">
          <span className="block h-full rounded-full" style={{ width: `${width}%`, background: loud > -6 ? 'var(--danger)' : loud > -14 ? 'var(--warn)' : 'var(--ok)', transition: 'width .5s' }} />
        </span>
        <span className="text-[11px] text-ink-3">24-bit · 48 kHz</span>
      </label>
      <span className="flex items-center gap-2.5" aria-label="What happens around a take">
        {STEP.map(([id, label, what]) => {
          const on = st.steps?.[id] !== false
          return (
            <label key={id} title={what} className="flex cursor-pointer items-center gap-1 text-[11.5px] text-ink-2">
              <input type="checkbox" checked={on} disabled={st.recording} onChange={() => press('step', `${id}=${on ? 'off' : 'on'}`)} className="h-3.5 w-3.5 accent-[var(--accent)]" />
              {label}
            </label>
          )
        })}
      </span>
      <span className="flex-1" />
      {wrong && <Button size="sm" onClick={() => press('folder', job)}>Record into this folder</Button>}
      {st.recording ? (
        <Button size="sm" variant="primary" className="!bg-danger" onClick={() => press('stop')}><Square size={12} /> Stop · {clock(st.seconds ?? 0)}</Button>
      ) : (
        <Button size="sm" variant="primary" disabled={!!st.blocked || !st.mic || !st.video} title={st.blocked || undefined} onClick={() => press('record')}><Circle size={12} className="fill-current" /> Record</Button>
      )}
      {!st.recording && st.blocked && <div className="basis-full text-[12px] text-warn">Record is off: {st.blocked}</div>}
      {(st.notes?.length ?? 0) > 0 && <div className="basis-full text-[12px] text-warn">{st.notes!.join(' ')}</div>}
      {!st.share && <div className="basis-full text-[12px] text-warn">The video share is not connected on the Mac, so takes cannot be delivered yet.</div>}
      {(st.takes ?? []).slice(0, 6).map((t) =>
        t.state === 'done' ? (
          <TakeDone key={t.id} t={t} press={press} />
        ) : (
          <div key={t.id} className="flex basis-full items-center gap-2 text-[12px]">
            <span className={cn('h-1.5 w-1.5 rounded-full', t.state === 'waiting' ? 'bg-warn' : 'bg-accent stage-live')} />
            <span className="text-ink">{t.id.slice(11).replace(/-/g, ':')}</span>
            <span className="text-ink-3">{t.seconds ? clock(t.seconds) : ''}</span>
            <span>{TAKE[t.state] ?? t.state}{t.progress ? ` ${t.progress}%` : ''}</span>
            {t.note && <span className="min-w-0 truncate text-warn">{t.note}</span>}
            {t.state === 'waiting' && (
              <>
                <button className="text-accent hover:underline" onClick={() => press('retry', t.id)}>Export this take</button>
                <button className="text-accent hover:underline" title="This take has no camera clip: export just the microphone recording" onClick={() => press('sound_only', t.id)}>Voiceover only</button>
                <button className="text-danger hover:underline" onClick={() => window.confirm('Delete this take from the Mac? It cannot be brought back.') && press('forget', t.id)}>Delete</button>
              </>
            )}
          </div>
        ),
      )}
    </div>
  )
}

/** Filming: pick the video's folder and a script, see the camera and microphone, record, and steer the teleprompter. */
export function Film() {
  const [job, setJob] = useState(jobFromHash)
  const [source, setSource] = useState('')
  const [picking, setPicking] = useState(false)
  const [at, setAt] = useState(0)
  const [done, setDone] = useState<Record<string, number[]>>(() => {
    try {
      return JSON.parse(localStorage.getItem('film-done') ?? '{}')
    } catch {
      return {}
    }
  })
  const [size, setSize] = useState(34)
  const toast = useToast()
  const qc = useQueryClient()
  const picker = useRef<HTMLInputElement>(null)
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.get<{ jobs: Job[] }>('/api/v1/jobs') })
  const prompter = useQuery({ queryKey: ['prompter'], queryFn: () => api.get<{ screen: Screen }>('/api/v1/prompter'), refetchInterval: 400 })
  const stations = useQuery({ queryKey: ['station'], queryFn: () => api.get<{ stations: Station[] }>('/api/v1/station'), refetchInterval: 1000 })
  const files = useQuery({ queryKey: ['scripts', job], queryFn: () => api.get<{ files: ScriptFile[]; uploads: (ScriptFile & { id: string })[] }>(`/api/v1/prompter/scripts?job=${encodeURIComponent(job)}`), enabled: !!job })
  const script = useQuery({ queryKey: ['film', source], queryFn: () => api.get<Script>(`/api/v1/prompter/script?source=${encodeURIComponent(source)}`), enabled: !!source, retry: false })
  const screen = prompter.data?.screen
  const station = stations.data?.stations.find((s) => s.on)
  const open = (jobs.data?.jobs ?? []).filter((j) => !j.archived).sort((a, b) => b.id.localeCompare(a.id))
  const choices = [...(files.data?.files ?? []), ...(files.data?.uploads ?? [])]

  // Nothing chosen yet: take the folder the station records into, else open the list straight away.
  const first = useRef(true)
  useEffect(() => {
    if (!first.current || job || !jobs.data || !stations.data) return
    first.current = false
    if (station?.video && open.some((j) => j.id === station.video)) setJob(station.video)
    else setPicking(true)
  }, [job, jobs.data, stations.data, station?.video, open])
  // A folder was chosen: its likeliest script is selected, ready to send.
  useEffect(() => {
    if (!files.data || files.data.files.concat(files.data.uploads).some((f) => f.source === source)) return
    setSource((files.data.files.find((f) => f.likely) ?? files.data.uploads[0] ?? files.data.files[0])?.source ?? '')
    setAt(0)
  }, [files.data, source])

  async function send(cmd: string, to?: number, src?: string) {
    try {
      await api.post('/api/v1/prompter/command', { cmd, source: cmd === 'load' ? (src ?? source) : '', to: to ?? 0 })
      if (cmd === 'load') toast.success(screen?.on ? 'On the prompter.' : 'Ready. It shows when the tablet opens the prompter.')
    } catch (e) {
      if (cmd !== 'seek') toast.error(e instanceof Error ? e.message : String(e))
    }
  }
  async function press(cmd: string, value = '') {
    if (!station) return
    try {
      await api.post('/api/v1/station/command', { machine: station.machine, cmd, value })
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    }
  }
  function pick(id: string) {
    setJob(id)
    setSource('')
    setPicking(false)
    if (station) void press('folder', id)
  }
  function choose(src: string) {
    setSource(src)
    setAt(0)
    if (src) void send('load', 0, src) // picking a script means you are about to read it
  }
  async function upload(file: File | undefined) {
    if (!file) return
    const body = new FormData()
    body.append('file', file)
    body.append('job', job)
    try {
      const r = await fetch('/api/v1/prompter/upload', { method: 'POST', body })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.detail || r.statusText)
      await qc.invalidateQueries({ queryKey: ['scripts', job] })
      choose(`upload:${d.id}`)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      if (picker.current) picker.current.value = ''
    }
  }
  const sections = script.data?.sections ?? []
  const cur = sections[Math.min(at, Math.max(0, sections.length - 1))]
  const key = source || job
  const ticked = done[key] ?? []
  function tick() {
    const next = ticked.includes(at) ? ticked.filter((i) => i !== at) : [...ticked, at]
    const all = { ...done, [key]: next }
    setDone(all)
    try {
      localStorage.setItem('film-done', JSON.stringify(all))
    } catch {
      /* private window: progress just does not persist */
    }
    if (!ticked.includes(at) && at < sections.length - 1) setAt(at + 1)
  }
  const onTablet = !!screen?.on && !!source && screen.source === source

  return (
    <>
      <PageHead
        title="Film"
        actions={
          <>
            <FolderPicker jobs={open} job={job} open={picking} setOpen={setPicking} onPick={pick} />
            {job && (
              <select aria-label="Script" value={source} onChange={(e) => choose(e.target.value)} className="h-8 max-w-[230px] rounded-[var(--radius-sm)] border border-border-strong bg-surface px-2 text-[13px] text-ink">
                {choices.length === 0 && <option value="">No script in this folder</option>}
                {choices.map((f) => <option key={f.source} value={f.source}>{f.name}</option>)}
              </select>
            )}
            <input ref={picker} type="file" accept=".md,.markdown,.txt,.pdf,.docx" className="hidden" onChange={(e) => upload(e.target.files?.[0])} />
            {job ? (
              <Button size="icon-sm" variant="ghost" aria-label="Upload another script" title="Upload another script" onClick={() => picker.current?.click()}><Upload size={14} /></Button>
            ) : (
              <Button size="sm" onClick={() => picker.current?.click()}><Upload size={13} /> Upload script</Button>
            )}
            <Button size="sm" disabled={!source} onClick={() => window.open('#/prompter' + (source ? `?source=${encodeURIComponent(source)}` : ''), '_blank')}><MonitorPlay size={13} /> Open here</Button>
            {source && !onTablet && <Button size="sm" variant="primary" onClick={() => send('load')}><MonitorPlay size={13} /> To the prompter</Button>}
            <Button size="sm" onClick={() => setSize((s) => Math.max(20, s - 4))} aria-label="Smaller text">A−</Button>
            <Button size="sm" onClick={() => setSize((s) => Math.min(72, s + 4))} aria-label="Larger text">A+</Button>
          </>
        }
      />
      {station ? (
        <StationBar st={station} job={job} press={press} />
      ) : (
        stations.data && (
          <div className="flex items-center gap-2 border-b border-border px-4 py-2 text-[12.5px] text-ink-3">
            <span className="h-2 w-2 shrink-0 rounded-full bg-border-strong" /> No film station is running. Open Plutus in the menu bar of the Mac to record from here.
          </div>
        )
      )}
      {prompter.data && !screen?.on && (
        <div className="flex items-center gap-2 border-b border-border px-4 py-2 text-[12.5px] text-ink-3">
          <span className="h-2 w-2 shrink-0 rounded-full bg-warn" /> No prompter is listening. Open the teleprompter on the tablet (plug it in, or go to /app#/prompter there).
        </div>
      )}
      {screen?.on && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-border px-4 py-2 text-[12.5px] text-ink-2">
          <span className="mr-2 flex min-w-0 items-center gap-2">
            <span className="h-2 w-2 shrink-0 rounded-full bg-ok" />
            <span className="truncate">Prompter: {screen.title || 'no script'} · {screen.percent ?? 0}%{screen.part ? ` · ${screen.part}` : ''}</span>
          </span>
          <Button size="sm" onClick={() => send('restart')}><SkipBack size={13} /> Start</Button>
          <Button size="sm" onClick={() => send('back')}><RotateCcw size={13} /> Replay part</Button>
          <Button size="sm" variant="primary" onClick={() => send('toggle')}>{screen.playing ? <Pause size={13} /> : <Play size={13} />} {screen.playing ? 'Pause' : 'Play'}</Button>
          <Button size="sm" onClick={() => send('next')}><SkipForward size={13} /> Next</Button>
          <Button size="sm" onClick={() => send('smaller')} aria-label="Smaller prompter text">A−</Button>
          <Button size="sm" onClick={() => send('bigger')} aria-label="Bigger prompter text">A+</Button>
          <Button size="sm" onClick={() => send('slower')}>Slower</Button>
          <span className="tabular-nums text-ink-3">{screen.speed ? `${screen.speed} words/min` : ''}</span>
          <Button size="sm" onClick={() => send('faster')}>Faster</Button>
          <Button size="sm" onClick={() => send('mirror')}>Mirror</Button>
        </div>
      )}
      {!job ? (
        <p className="p-10 text-center text-[14px] text-ink-3">Choose the video's folder to start.</p>
      ) : !cur ? (
        <p className="p-10 text-center text-[14px] text-ink-3">{script.isLoading || files.isLoading ? 'Loading…' : script.error ? String((script.error as Error).message) : 'This folder has no script yet. Upload one with the arrow at the top.'}</p>
      ) : (
        <div className="flex min-h-0 flex-1">
          <aside className="w-[220px] shrink-0 overflow-y-auto border-r border-border p-2">
            {sections.map((s, i) => (
              <button key={i} onClick={() => setAt(i)} className={cn('mb-0.5 flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-[12.5px]', i === at ? 'bg-accent-weak text-ink' : 'text-ink-2 hover:bg-surface-hover')}>
                <span className={cn('flex h-4 w-4 shrink-0 items-center justify-center rounded-full border', ticked.includes(i) ? 'border-ok bg-ok text-white' : 'border-border-strong')}>{ticked.includes(i) && <Check size={10} />}</span>
                <span className="truncate">{s.title || `Part ${i + 1}`}</span>
              </button>
            ))}
            <div className="px-2.5 pt-2 text-[11px] text-ink-3">{ticked.length} of {sections.length} filmed · {script.data?.file || script.data?.title}</div>
          </aside>
          <section className="flex min-w-0 flex-1 flex-col">
            <div className="flex-1 overflow-y-auto px-10 py-8">
              <div className="mx-auto max-w-[900px]">
                {cur.title && <div className="mb-6 text-[15px] font-semibold uppercase tracking-wide text-ink-3">{cur.title}</div>}
                <div className="whitespace-pre-wrap font-medium text-ink" style={{ fontSize: size, lineHeight: 1.5 }}>{cur.text.replace(/\n{2,}/g, '\n\n')}</div>
              </div>
            </div>
            <div className="flex items-center justify-center gap-3 border-t border-border py-3">
              <Button onClick={() => setAt(Math.max(0, at - 1))} disabled={at === 0}><ChevronLeft size={15} /> Back</Button>
              <Button variant="primary" onClick={tick}><Check size={15} /> {ticked.includes(at) ? 'Filmed (undo)' : 'Filmed, next'}</Button>
              <Button onClick={() => setAt(Math.min(sections.length - 1, at + 1))} disabled={at >= sections.length - 1}>Next <ChevronRight size={15} /></Button>
            </div>
          </section>
          {onTablet && script.data && <Mirror script={script.data} screen={screen!} onSeek={(to) => void send('seek', to)} />}
        </div>
      )}
      <Figure
        desk="film"
        who="director"
        name="Director"
        job={job || undefined}
        about={job ? (open.find((j) => j.id === job)?.title ?? job) : 'Choose a folder first'}
        hello={job ? 'I have this video in front of me. Ask what is left to film, how to say a line, or have me look at a take.' : 'Choose the video folder at the top, then I know what we are filming.'}
        options={job ? ['What is left to film?', 'What order is quickest to shoot?', 'Look at my last take', 'Make this line easier to say: …'] : []}
      />
    </>
  )
}
