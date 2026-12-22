import React, { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Archive, ArchiveRestore, ChevronRight, File, Folder, Pin, Plus, RefreshCw, ChevronUp } from 'lucide-react'
import { api } from '@/lib/api'
import { PageHead, PageBody } from '@/components/PageHead'
import { Card, CardHeader } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Drawer } from '@/components/ui/Drawer'
import { Figure } from '@/components/Figure'
import { EmptyState } from '@/components/ui/EmptyState'
import { useToast } from '@/components/ui/Toast'
import { cn } from '@/lib/cn'
import { navigate } from '@/lib/router'

type Status = 'todo' | 'active' | 'done' | 'skipped'
interface Stage {
  id: string
  label: string
  status: Status
  auto: Status
  manual: boolean
  files: number
  first: number | null
  last: number | null
  evidence: string[]
}
interface Job {
  id: string
  title: string
  start: string
  sponsored: boolean
  stages: Stage[]
  current: string
  last_activity: number | null
  idle_days: number | null
  archived: boolean
  /** Where the folder sits on the NAS: open, archive or flat. */
  where?: string
  archived_manual: boolean
  pinned: boolean
  deadline: string
  note: string
  publish_url: string
  script: string
  final_export: string
  thumbnails: string[]
  thumbnail: string
  youtube_thumbnail: string
  label: string
  actions: { id: string; label: string; route?: string }[]
  tasks: { id: number; kind: string; agent: string; status: string; reason: string; blocked: boolean }[]
  published: { id: string; title: string; date: string; views: number | null } | null
  match?: Match
}
interface MatchCandidate {
  id: string
  title: string
  date: string
  kind: string
  score: number
  why: string
  taken: boolean
}
// Why an upload is (or is not) on the job: pinned by hand, a link in the files, the pack, the title.
interface Match {
  reason: '' | 'url' | 'pinned' | 'link' | 'pack' | 'title' | 'unlinked' | 'ambiguous'
  why: string
  pin: string
  candidates: MatchCandidate[]
}
const MATCH_REASON: Record<string, string> = {
  url: 'URL saved by hand',
  pinned: 'pinned by hand',
  link: 'link in the files',
  pack: 'title in the upload pack',
  title: 'title and date',
}

/** Pick the upload that belongs to a job, unlink a wrong one, or go back to automatic. */
function MatchControl({ job, onPin }: { job: Job; onPin: (video: string) => void }) {
  const m = job.match
  const [manual, setManual] = useState('')
  if (!m) return null
  const current = job.published?.id ?? ''
  const others = m.candidates.filter((c) => c.id !== current)
  return (
    <section className="space-y-1.5 text-[12px] text-ink-2">
      <div className="font-semibold text-ink">Upload on the channel</div>
      {job.published ? (
        <div title={m.why}>
          Matched to <span className="text-ink">{job.published.title || job.published.id}</span>
          {MATCH_REASON[m.reason] ? ` (${MATCH_REASON[m.reason]})` : ''}. <span className="text-ink-3">{m.why}</span>
        </div>
      ) : m.reason === 'url' ? (
        <div>The published URL above was saved by hand.</div>
      ) : (
        <div title={m.why}>
          {m.reason === 'unlinked'
            ? 'Unlinked by hand: no upload is matched.'
            : m.reason === 'ambiguous'
              ? 'No match: more than one upload fits. Pick the right one.'
              : 'No upload is matched. A match is only made when it is certain.'}
        </div>
      )}
      {m.reason !== 'url' && others.length > 0 && (
        <div className="space-y-1">
          {others.map((c) => (
            <div key={c.id} className="flex items-center gap-2" title={c.why}>
              <Button size="sm" onClick={() => onPin(c.id)}>
                This one
              </Button>
              <a className="min-w-0 flex-1 truncate text-ink hover:underline" href={`https://youtu.be/${c.id}`} target="_blank" rel="noreferrer">
                {c.title}
              </a>
              <span className="shrink-0 text-[11px] text-ink-3">
                {c.kind === 'short' ? 'Short · ' : ''}
                {c.date || 'no date'}
                {c.taken ? ' · on another video' : ''}
              </span>
            </div>
          ))}
        </div>
      )}
      {m.reason !== 'url' && (
        <div className="flex flex-wrap items-center gap-1.5">
          <input
            className="h-7 min-w-[180px] flex-1 rounded-[6px] border border-border bg-surface px-2 text-[12px] text-ink"
            placeholder="Or paste the YouTube URL or video id"
            value={manual}
            onChange={(e) => setManual(e.target.value)}
          />
          <Button
            size="sm"
            disabled={!manual.trim()}
            onClick={() => {
              onPin(manual.trim())
              setManual('')
            }}
          >
            Pin
          </Button>
          {(job.published || m.reason === 'ambiguous') && m.reason !== 'unlinked' && (
            <Button size="sm" onClick={() => onPin('none')} title="No upload on the channel is this video">
              {job.published ? 'Wrong video, unlink' : 'None of them'}
            </Button>
          )}
          {m.pin && (
            <Button size="sm" variant="ghost" onClick={() => onPin('')} title="Drop the manual choice and match automatically again">
              Back to automatic
            </Button>
          )}
        </div>
      )}
    </section>
  )
}
interface Activity {
  ts: number
  job: string
  who: string
  text: string
}
interface Label {
  id: string
  name: string
  color: string
}
interface Board {
  labels: Label[]
  root: string
  mounted: boolean
  stages: { id: string; label: string }[]
  jobs: Job[]
  activity: Activity[]
}
interface FileRow {
  name: string
  rel: string
  dir: boolean
  kind: string
}
interface Detail {
  job: Job
  labels?: Label[]
  rel: string
  files: FileRow[]
  activity: Activity[]
}

const AGENT_NAME: Record<string, string> = {
  manager: 'Channel Manager',
  researcher: 'Researcher',
  writer: 'Writer',
  editor: 'Senior Editor',
  motion: 'Motion Graphics',
  thumbnail: 'Thumbnail Maker',
  shorts: 'Shorts Editor',
  publisher: 'Publisher',
}

/** One colour per stage, the same everywhere on the page. */
const STAGE_COLOR: Record<string, string> = {
  research: 'var(--room-slate)',
  script: 'var(--room-indigo)',
  test: 'var(--room-teal)',
  film: 'var(--room-violet)',
  edit: 'var(--room-rose)',
  packaging: 'var(--room-amber)',
  publish: 'var(--room-lime)',
  shorts: 'var(--ok)',
}
const fileUrl = (job: string, rel: string) =>
  `/api/v1/jobs/file?job=${encodeURIComponent(job)}&rel=${encodeURIComponent(rel)}`
const dayLabel = (ts: number) =>
  new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })

/** The pipeline as arrows: finished stages tinted, the current one solid, the rest empty. */
/** Which stage an agent's task works on, so that stage can show it is being worked on. */
const TASK_STAGE: Record<string, string> = {
  research: 'research',
  script: 'script',
  edit_plan: 'edit',
  motion: 'edit',
  thumbnail: 'packaging',
  upload_pack: 'packaging',
  shorts: 'shorts',
}

/** Something inside the row that acts on its own without opening the row. */
function inner(onAct: () => void) {
  return {
    role: 'button',
    tabIndex: 0,
    onClick: (e: React.MouseEvent) => {
      e.stopPropagation()
      onAct()
    },
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault()
        e.stopPropagation()
        onAct()
      }
    },
  }
}

function Stepper({ job, onShorts }: { job: Job; onShorts: () => void }) {
  const working = new Set(job.tasks.filter((t) => t.status === 'running' || t.status === 'queued').map((t) => TASK_STAGE[t.kind]))
  const canShorts = job.actions.some((a) => a.id === 'shorts')
  return (
    <div className="flex min-w-0 flex-1" role="list" aria-label={`Stages of ${job.title}`}>
      {job.stages.map((s, i) => {
        const current = s.id === job.current
        // The first stage that is not finished: coloured once work on it has started,
        // light grey while it is only ready to be picked up.
        const skipped = s.status === 'skipped'
        const live = working.has(s.id)
        const started = (current && s.status === 'active') || live
        const ready = current && s.status === 'todo' && !live
        const color = STAGE_COLOR[s.id]
        const first = i === 0
        // Live and no Shorts yet: the Shorts arrow is the button that makes them.
        const makeShorts = s.id === 'shorts' && canShorts && !live
        return (
          <div
            key={s.id}
            {...(makeShorts ? inner(onShorts) : {})}
            role="listitem"
            title={`${s.label}: ${skipped ? 'not needed for this video' : s.status === 'done' ? 'done' : started ? 'working on it' : ready ? 'ready to start' : s.status === 'active' ? 'started' : 'not started'}`}
            className={cn(
              'relative flex h-7 min-w-0 flex-1 items-center justify-center text-[11px] font-medium',
              live && 'stage-live',
              makeShorts && 'cursor-pointer hover:brightness-110',
            )}
            style={{
              marginLeft: first ? 0 : -7,
              clipPath: first
                ? 'polygon(0 0, calc(100% - 9px) 0, 100% 50%, calc(100% - 9px) 100%, 0 100%)'
                : 'polygon(0 0, calc(100% - 9px) 0, 100% 50%, calc(100% - 9px) 100%, 0 100%, 9px 50%)',
              background: makeShorts
                ? 'var(--accent)'
                : started
                ? color
                : ready
                  ? '#D3D1C7'
                  : s.status === 'done'
                    ? `color-mix(in srgb, ${color} 30%, var(--surface))`
                    : s.status === 'active'
                      ? `color-mix(in srgb, ${color} 14%, var(--surface-2))`
                      : 'var(--surface-hover)',
              color: started || makeShorts ? '#fff' : ready ? '#2C2C2A' : s.status === 'todo' || skipped ? 'var(--ink-3)' : 'var(--ink)',
              textDecoration: skipped ? 'line-through' : undefined,
            }}
          >
            <span className="truncate px-3">
              {makeShorts ? '+ Make Shorts' : (
                <>
                  {s.status === 'done' ? '✓ ' : ''}
                  {s.label}
                </>
              )}
            </span>
          </div>
        )
      })}
    </div>
  )
}

function JobRow({
  job,
  labels,
  onDetails,
  onAction,
}: {
  job: Job
  labels: Label[]
  onDetails: (id: string) => void
  onAction: (job: Job, action: Job['actions'][number]) => void
}) {
  const label = labels.find((l) => l.id === job.label)
  const thumbBusy = job.tasks.some((t) => t.kind === 'thumbnail' && (t.status === 'running' || t.status === 'queued'))
  const [open, setOpen] = useState(false)
  return (
    <div className="border-b border-border last:border-b-0">
      <button
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={cn('flex w-full items-center gap-3 px-3 py-2.5 text-left', label ? 'hover:brightness-110' : 'hover:bg-surface-hover')}
        // A labelled video's whole row is its label's colour.
        style={label ? { background: label.color } : undefined}
        title={label ? label.name : undefined}
      >
        <ChevronRight size={14} className={cn('shrink-0 transition-transform', label ? 'text-white/80' : 'text-ink-3', open && 'rotate-90')} />
        {job.youtube_thumbnail || job.thumbnail ? (
          <img
            src={job.youtube_thumbnail || fileUrl(job.id, job.thumbnail)}
            alt=""
            loading="lazy"
            referrerPolicy="no-referrer"
            className="h-9 w-16 shrink-0 rounded-[4px] object-cover"
          />
        ) : thumbBusy ? (
          // The Thumbnail Maker is on it: the empty spot breathes.
          <div title="The Thumbnail Maker is working on it" className="stage-live h-9 w-16 shrink-0 rounded-[4px]" style={{ background: STAGE_COLOR.packaging }} />
        ) : (
          // No thumbnail: the empty spot is the button that drafts one.
          <div
            {...inner(() => onAction(job, { id: 'thumbnail', label: 'Draft a thumbnail' }))}
            title="Draft a thumbnail"
            className="flex h-9 w-16 shrink-0 cursor-pointer items-center justify-center rounded-[4px] border border-dashed border-border-strong text-[10.5px] font-medium text-ink-3 hover:border-accent hover:text-accent"
            style={label ? { borderColor: 'rgba(255,255,255,.6)', color: '#fff' } : undefined}
          >
            + Draft
          </div>
        )}
        <div className="w-[200px] shrink-0">
          <div className={cn('truncate text-[13px] font-semibold', label ? 'text-white' : 'text-ink')}>{job.title}</div>
          {job.deadline && (
            <div className={cn('text-[11px]', label ? 'font-semibold text-white' : 'text-danger')}>due {job.deadline.slice(5)}</div>
          )}
        </div>
        <Stepper job={job} onShorts={() => onAction(job, { id: 'shorts', label: 'Make Shorts' })} />
      </button>
      {open && (
        <div className="border-t border-border bg-surface-2 px-4 py-3 pl-[52px]">
          <div className="space-y-1.5 text-[12px] text-ink-2">
            <div>Started {job.start}{job.idle_days ? ` · last touched ${job.idle_days}d ago` : ' · touched today'}</div>
            {job.published && (
              <div title={job.match?.why ? `Why this upload: ${job.match.why}` : undefined}>
                Live since {job.published.date || 'recently'}:{' '}
                <a className="text-accent hover:underline" href={job.publish_url} target="_blank" rel="noreferrer">
                  {job.published.title}
                </a>
                {job.published.views != null && ` · ${job.published.views.toLocaleString()} views`}
                {job.match && MATCH_REASON[job.match.reason] && (
                  <span className="text-ink-3"> · matched by {MATCH_REASON[job.match.reason]}</span>
                )}{' '}
                <button type="button" className="text-ink-3 underline hover:text-accent" onClick={() => onDetails(job.id)}>
                  wrong video?
                </button>
              </div>
            )}
            {!job.published && !job.publish_url && job.match && job.match.candidates.length > 0 && (
              <div title={job.match.why || 'A match is only made when it is certain'}>
                {job.match.reason === 'unlinked' ? 'Upload unlinked by hand' : 'Not matched to an upload'} ·{' '}
                <button type="button" className="text-accent hover:underline" onClick={() => onDetails(job.id)}>
                  {job.match.candidates.length} possible, pick one
                </button>
              </div>
            )}
            {job.note && <div className="text-ink">{job.note}</div>}
            {job.tasks.map((t) => (
              <div key={t.id} className={t.status === 'failed' || t.blocked ? 'text-danger' : 'text-ink'}>
                {AGENT_NAME[t.agent] ?? t.agent}:{' '}
                {t.blocked ? 'blocked by a failed step' : t.status === 'running' ? `working on ${t.kind.replace('_', ' ')}` : t.status === 'failed' ? `${t.kind.replace('_', ' ')} failed. ${t.reason}` : `${t.kind.replace('_', ' ')} is next in line`}
              </div>
            ))}
            <div className="flex flex-wrap gap-1.5 pt-1">
              {job.actions.filter((a) => a.id !== 'thumbnail' && a.id !== 'shorts').map((a) => (
                <Button key={a.id} size="sm" variant="primary" onClick={() => onAction(job, a)}>
                  {a.label}
                </Button>
              ))}
              <Button size="sm" onClick={() => navigate(`chat?job=${encodeURIComponent(job.id)}`)}>
                Talk about it
              </Button>
            </div>
            <Button size="sm" onClick={() => onDetails(job.id)}>
              Files, thumbnails and settings
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}

function JobDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [rel, setRel] = useState('')
  const [preview, setPreview] = useState<{ name: string; text: string } | null>(null)
  const { data } = useQuery({
    queryKey: ['job', id, rel],
    queryFn: () =>
      api.get<Detail>(`/api/v1/jobs/detail?job=${encodeURIComponent(id)}&rel=${encodeURIComponent(rel)}`),
  })
  const job = data?.job

  async function save(changes: Record<string, unknown>) {
    try {
      await api.post('/api/v1/jobs/update', { job: id, ...changes })
      qc.invalidateQueries({ queryKey: ['job', id] })
      qc.invalidateQueries({ queryKey: ['jobs'] })
    } catch (e) {
      toast.error(String(e))
    }
  }

  async function pin(video: string) {
    try {
      await api.post('/api/v1/jobs/match', { job: id, video })
      qc.invalidateQueries({ queryKey: ['job', id] })
      qc.invalidateQueries({ queryKey: ['jobs'] })
    } catch (e) {
      toast.error(String(e))
    }
  }

  async function openFile(f: FileRow) {
    if (f.dir) {
      setPreview(null)
      setRel(f.rel)
    } else if (f.kind === 'text') {
      try {
        setPreview(await api.get<{ name: string; text: string }>(fileUrl(id, f.rel)))
      } catch (e) {
        toast.error(String(e))
      }
    } else if (f.kind !== 'other') {
      window.open(fileUrl(id, f.rel), '_blank', 'noopener')
    }
  }

  const input =
    'h-8 w-full rounded-[var(--radius-sm)] border border-border-strong bg-surface px-2 text-[13px] text-ink'
  return (
    <Drawer open onClose={onClose} title={job?.title ?? id}>
      {!job ? (
        <p className="text-[13px] text-ink-3">Loading…</p>
      ) : (
        <div className="space-y-5">
          <label className="block text-[11.5px] text-ink-3">
            Title (click to rename)
            <input
              key={job.title}
              defaultValue={job.title}
              aria-label="Title of this video"
              onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== job.title && save({ title: e.target.value.trim() })}
              onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
              className="mt-0.5 h-9 w-full rounded-[var(--radius-sm)] border border-transparent bg-transparent px-2 text-[16px] font-semibold text-ink hover:border-border-strong focus:border-accent focus:bg-surface"
            />
          </label>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => save({ pinned: !job.pinned })}>
              <Pin size={13} /> {job.pinned ? 'Unpin' : 'Pin'}
            </Button>
            {job.published && job.where === 'open' && (
              <Button
                size="sm"
                variant="primary"
                title="Moves the folder on the NAS from the open jobs into the archive"
                onClick={async () => {
                  try {
                    const r = await api.post<{ to: string }>('/api/v1/jobs/archive_now', { job: job.id })
                    toast.success(`Archived to ${r.to}.`)
                    qc.invalidateQueries({ queryKey: ['jobs'] })
                    onClose()
                  } catch (e) {
                    toast.error(e instanceof Error ? e.message : String(e))
                  }
                }}
              >
                <Archive size={13} /> Archive project
              </Button>
            )}
            <Button size="sm" onClick={() => save({ archived: !job.archived })}>
              {job.archived ? <ArchiveRestore size={13} /> : <Archive size={13} />}
              {job.archived ? 'Bring back' : 'Archive'}
            </Button>
            {job.archived_manual && (
              <Button size="sm" variant="ghost" onClick={() => save({ archived_auto: true })}>
                Automatic
              </Button>
            )}
          </div>

          <section>
            <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-ink-3">Label</h3>
            <div className="flex flex-wrap gap-1.5">
              {(data.labels ?? []).map((l) => (
                <button
                  key={l.id}
                  aria-pressed={job.label === l.id}
                  onClick={() => save({ label: job.label === l.id ? '' : l.id })}
                  className="inline-flex h-7 items-center gap-1.5 rounded-full border px-3 text-[12px]"
                  style={{
                    borderColor: l.color,
                    background: job.label === l.id ? l.color : 'transparent',
                    color: job.label === l.id ? '#fff' : 'var(--ink)',
                  }}
                >
                  {l.name}
                </button>
              ))}
            </div>
          </section>

          <section>
            <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-ink-3">Stages</h3>
            <div className="space-y-1.5">
              {job.stages.map((s) => (
                <div key={s.id} className="flex items-center gap-2">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: STAGE_COLOR[s.id] }} />
                  <div className="min-w-0 flex-1">
                    <div className="text-[13px] text-ink">{s.label}</div>
                    <div className="truncate text-[11px] text-ink-3">
                      {s.evidence.join(', ') || 'No files yet'}
                    </div>
                  </div>
                  <select
                    aria-label={`${s.label} status`}
                    className={cn(input, 'w-[120px]')}
                    value={s.manual ? s.status : 'auto'}
                    onChange={(e) => save({ stages: { [s.id]: e.target.value } })}
                  >
                    <option value="auto">Auto: {s.auto}</option>
                    <option value="todo">To do</option>
                    <option value="active">In progress</option>
                    <option value="done">Done</option>
                  </select>
                </div>
              ))}
            </div>
          </section>

          <section className="grid grid-cols-2 gap-3">
            <label className="text-[12px] text-ink-2">
              Deadline
              <input
                type="date"
                className={cn(input, 'mt-1')}
                defaultValue={job.deadline}
                onBlur={(e) => e.target.value !== job.deadline && save({ deadline: e.target.value })}
              />
            </label>
            <label className="text-[12px] text-ink-2">
              Published URL
              <input
                className={cn(input, 'mt-1')}
                placeholder="https://youtu.be/…"
                defaultValue={job.publish_url}
                onBlur={(e) => e.target.value !== job.publish_url && save({ publish_url: e.target.value })}
              />
            </label>
            <label className="col-span-2 text-[12px] text-ink-2">
              Note
              <textarea
                className={cn(input, 'mt-1 h-16 py-1.5')}
                defaultValue={job.note}
                onBlur={(e) => e.target.value !== job.note && save({ note: e.target.value })}
              />
            </label>
          </section>

          <MatchControl job={job} onPin={pin} />

          {job.thumbnails.length > 0 && (
            <section>
              <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-ink-3">
                Thumbnails
              </h3>
              <div className="grid grid-cols-3 gap-2">
                {job.thumbnails.map((t) => (
                  <button
                    key={t}
                    title={`Use ${t} as the cover`}
                    onClick={() => save({ thumbnail: t })}
                    className={cn(
                      'overflow-hidden rounded-[var(--radius-sm)] border',
                      t === job.thumbnail ? 'border-accent' : 'border-border',
                    )}
                  >
                    <img src={fileUrl(id, t)} alt={t} loading="lazy" className="aspect-video w-full object-cover" />
                  </button>
                ))}
              </div>
            </section>
          )}

          <section>
            <div className="mb-2 flex items-center gap-2">
              <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-3">
                Files /{data.rel}
              </h3>
              {data.rel && (
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label="Up one folder"
                  onClick={() => setRel(data.rel.split('/').slice(0, -1).join('/'))}
                >
                  <ChevronUp size={14} />
                </Button>
              )}
            </div>
            <div className="max-h-64 overflow-y-auto rounded-[var(--radius-sm)] border border-border">
              {data.files.map((f) => (
                <button
                  key={f.rel}
                  onClick={() => openFile(f)}
                  className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[12.5px] text-ink hover:bg-surface-hover"
                >
                  {f.dir ? <Folder size={13} className="text-ink-3" /> : <File size={13} className="text-ink-3" />}
                  <span className="truncate">{f.name}</span>
                </button>
              ))}
            </div>
            {preview && (
              <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-[var(--radius-sm)] border border-border bg-surface-2 p-3 text-[12px] text-ink">
                {preview.text}
              </pre>
            )}
          </section>

          {data.activity.length > 0 && (
            <section>
              <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-ink-3">Work done</h3>
              <ul className="space-y-1 text-[12.5px] text-ink-2">
                {data.activity.map((a) => (
                  <li key={a.ts + a.text}>
                    <span className="text-ink-3">{dayLabel(a.ts)}</span> {a.text}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </Drawer>
  )
}

export function Jobs() {
  const [showArchived, setShowArchived] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  const [filter, setFilter] = useState<string | null>(null) // null = all, '' = unlabelled
  const [talking, setTalking] = useState(false)
  const [seed, setSeed] = useState<string | undefined>(undefined)

  const toast = useToast()
  const qc = useQueryClient()
  const { data, isLoading } = useQuery({
    queryKey: ['jobs'],
    queryFn: () => api.get<Board>('/api/v1/jobs'),
  })

  async function act(job: Job, a: Job['actions'][number]) {
    if (a.route) return navigate(`${a.route}?job=${encodeURIComponent(job.id)}`)
    try {
      await api.post('/api/v1/studio/action', { job: job.id, action: a.id })
      toast.success(`${a.label}: handed to the team.`)
      qc.setQueryData(['jobs'], await api.get<Board>('/api/v1/jobs?refresh=1'))
    } catch (e) {
      toast.error(String(e))
    }
  }

  async function rescan() {
    setRefreshing(true)
    try {
      qc.setQueryData(['jobs'], await api.get<Board>('/api/v1/jobs?refresh=1'))
    } finally {
      setRefreshing(false)
    }
  }

  const all = data?.jobs ?? []
  const archived = all.filter((j) => j.archived)
  const shown = (rows: Job[]) => (filter === null ? rows : rows.filter((j) => (j.label || '') === filter))
  const active = all.filter((j) => !j.archived)

  return (
    <>
      <PageHead
        title="YouTube Studio"
                actions={
          <>
            <Button
              size="sm"
              variant="primary"
              onClick={async () => {
                // An empty video at the start: rename it and talk it through in its own chat.
                try {
                  const r = await api.post<{ job: string }>('/api/v1/film/folder', { title: 'New video', numbered: true })
                  qc.setQueryData(['jobs'], await api.get<Board>('/api/v1/jobs?refresh=1'))
                  setOpen(r.job)
                  setSeed('')
                  setTalking(true)
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : String(e))
                }
              }}
            >
              <Plus size={14} /> New idea
            </Button>
            <Button size="sm" onClick={rescan} disabled={refreshing}>
              <RefreshCw size={13} className={refreshing ? 'animate-spin' : ''} /> Rescan
            </Button>
          </>
        }
      />
      <PageBody>
        {isLoading ? (
          <p className="text-[13px] text-ink-3">Reading the video folders…</p>
        ) : !data?.mounted ? (
          <EmptyState
            icon={Folder}
            title="The YouTube folder is not mounted"
            hint={`Nothing found at ${data?.root}. Mount the NAS folder there or set YOUTUBE_ROOT.`}
          />
        ) : (
          <div className="space-y-5">
            <div className="flex flex-wrap gap-1.5">
              {[{ id: null as string | null, name: 'All', color: '' }, ...data.labels, { id: '', name: 'No label', color: '' }].map((l) => (
                <button
                  key={String(l.id)}
                  aria-pressed={filter === l.id}
                  onClick={() => setFilter(l.id)}
                  className={cn(
                    'inline-flex h-7 items-center gap-1.5 rounded-full border px-3 text-[12px]',
                    filter === l.id ? 'border-border-strong bg-surface-hover text-ink' : 'border-border text-ink-2 hover:bg-surface-hover',
                  )}
                >
                  {l.color && <span className="h-2 w-2 rounded-full" style={{ background: l.color }} />}
                  {l.name}
                </button>
              ))}
            </div>

            <Card>
              <CardHeader title="In progress" />
              {active.length === 0 ? (
                <p className="px-4 pb-4 text-[12.5px] text-ink-3">Nothing in progress.</p>
              ) : (
                shown(active).map((j) => <JobRow key={j.id} job={j} labels={data.labels} onDetails={setOpen} onAction={act} />)
              )}
            </Card>

            <Card>
              <button
                aria-expanded={showArchived}
                onClick={() => setShowArchived((v) => !v)}
                className="flex w-full items-center gap-2 px-4 py-3 text-left"
              >
                <ChevronRight size={14} className={cn('text-ink-3 transition-transform', showArchived && 'rotate-90')} />
                <Archive size={14} className="text-ink-3" />
                <span className="text-[13px] font-semibold text-ink">Archive</span>
                <span className="text-[12px] text-ink-3">{archived.length}</span>
              </button>
              {showArchived && shown(archived).map((j) => <JobRow key={j.id} job={j} labels={data.labels} onDetails={setOpen} onAction={act} />)}
            </Card>

            {data.activity.length > 0 && (
              <Card>
                <CardHeader title="Work done" subtitle="Logged by sessions as deliverables land." />
                <ul className="space-y-1 px-4 pb-3.5 text-[12.5px] text-ink-2">
                  {data.activity.slice(0, 12).map((a) => (
                    <li key={a.ts + a.text}>
                      <span className="text-ink-3">{dayLabel(a.ts)}</span> {a.text}
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </div>
        )}
      </PageBody>
      {open && <JobDrawer id={open} onClose={() => setOpen(null)} />}
      {!talking && (
        <Figure
          desk="thumbs"
          who="thumbnail"
          name="Thumbnails"
          shift={150}
          job={open ?? undefined}
          about={open ? (data?.jobs.find((x) => x.id === open)?.title ?? open) : 'Thumbnails in general'}
          hello="Tell me what you want from a thumbnail, what won an A/B test, or what you are tired of. I write it down and start from it every time."
          options={open ? ['Make a thumbnail for this video', 'This A/B test result: …', 'What do you know about what I like?'] : ['This A/B test result: …', 'Remember this about my thumbnails: …', 'What do you know about what I like?']}
        />
      )}
      <Figure
        desk="videos"
        who="manager"
        name="Channel Manager"
        job={open ?? undefined}
        about={open ? (data?.jobs.find((x) => x.id === open)?.title ?? open) : 'New ideas and the whole channel'}
        hello={open ? 'How can I help with this one? Tell me the idea, ask what the next step is, or say what you want made or changed. I bring in the researcher, the writer and the others.' : 'Got an idea? Tell me in your own words. I check what we have, say what is in the way, and set the video up when we agree.'}
        options={open ? ['What is the next step?', 'Here is the idea: …', 'Research this first', 'What is missing before publishing?'] : ['I have a new video idea: …', 'What should I work on next?', 'Is this possible: …']}
        open={talking}
        seed={seed}
        onOpenChange={(o) => {
          setTalking(o)
          if (!o) setSeed(undefined)
        }}
      />
    </>
  )
}
