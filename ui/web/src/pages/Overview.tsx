import { copyText } from '@/lib/clipboard'
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarDays, Copy } from 'lucide-react'
import { api } from '@/lib/api'
import { PageHead, PageBody } from '@/components/PageHead'
import { Card, CardHeader } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Drawer } from '@/components/ui/Drawer'
import { useToast } from '@/components/ui/Toast'
import { WORKER_RAMP } from '@/components/PixelArt'
import { Floor, canEdit } from '@/components/overview/Floor'
import { EditorDesk } from '@/components/overview/EditorDesk'
import { ago } from '@/lib/format'
import { ActivityIcon, ServiceMark, SERVICE_NAME, activityOf } from '@/components/overview/activity'
import type { Data, Machine, Schedule, Worker } from '@/components/overview/types'
import { cn } from '@/lib/cn'

interface Run {
  id: number
  machine: string
  kind: string
  job: string
  started: number
  finished: number
  ok: number
  text: string
}

const ABILITY: Record<string, { dot: string; label: string }> = {
  running: { dot: 'var(--ok)', label: 'runs by itself' },
  ready: { dot: 'var(--accent)', label: 'on request' },
  planned: { dot: 'var(--border-strong)', label: 'not built yet' },
}
const DAYS = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su']
function fmtClock(ts: number) {
  return new Date(ts * 1000).toLocaleString(undefined, { weekday: 'short', hour: '2-digit', minute: '2-digit' })
}

/** The last two days of an agent's work as a strip, then the runs as a list. */
function Timeline({ id, color }: { id: string; color: string }) {
  const { data } = useQuery({
    queryKey: ['agent', id],
    queryFn: () => api.get<{ runs: Run[]; queue: { id: number; kind: string; job: string }[] }>(`/api/v1/studio/agent?id=${id}`),
    refetchInterval: 15_000,
  })
  const now = Date.now() / 1000
  const span = 48 * 3600
  const runs = data?.runs ?? []
  return (
    <div>
      <div className="relative h-5 rounded-[4px] bg-surface-hover" aria-hidden="true">
        {runs
          .filter((r) => (r.finished || now) > now - span)
          .map((r) => {
            const a = Math.max(0, (r.started - (now - span)) / span) * 100
            const b = Math.min(100, (((r.finished || now) - (now - span)) / span) * 100)
            return <span key={r.id} className={cn('absolute inset-y-0 rounded-[2px]', !r.finished && 'stage-live')} style={{ left: `${a}%`, width: `max(3px, ${b - a}%)`, background: r.finished && !r.ok ? 'var(--danger)' : color }} />
          })}
      </div>
      <div className="mt-0.5 flex justify-between text-[10.5px] text-ink-3">
        <span>2 days ago</span>
        <span>now</span>
      </div>
      {(data?.queue.length ?? 0) > 0 && (
        <div className="mt-2 text-[12px] text-ink">
          Waiting: {data!.queue.map((q) => `${q.kind.replace('_', ' ')} (${q.job.slice(9) || 'channel'})`).join(', ')}
        </div>
      )}
      <ul className="mt-2 space-y-1 text-[12px]">
        {runs.slice(0, 12).map((r) => (
          <li key={r.id} className="flex gap-2">
            <span className="w-[88px] shrink-0 text-ink-3">{fmtClock(r.started)}</span>
            <span className={cn('min-w-0 flex-1', r.finished && !r.ok ? 'text-danger' : 'text-ink')}>
              {r.kind.replace('_', ' ') || 'round'}
              {r.job && r.job !== 'channel' ? ` · ${r.job.slice(9)}` : ''}
              <span className="text-ink-3">
                {' '}
                · {r.finished ? `${Math.max(1, Math.round((r.finished - r.started) / 60))} min` : 'running'}
                {r.machine ? ` · ${r.machine}` : ''}
              </span>
            </span>
          </li>
        ))}
        {runs.length === 0 && <li className="text-ink-3">No runs recorded yet.</li>}
      </ul>
    </div>
  )
}

function WorkerDetail({ w, data, post }: { w: Worker; data: Data; post: (path: string, body: unknown) => void }) {
  const select = 'h-8 rounded-[var(--radius-sm)] border border-border-strong bg-surface px-2 text-[13px] text-ink'
  const at = data.machines.find((m) => m.id === w.at)?.name ?? w.at
  const act = activityOf(w)
  return (
    <div className="space-y-4 text-[13px] text-ink-2">
      <p>{w.about}</p>
      <div className="rounded-[var(--radius-sm)] bg-surface-2 px-3 py-2 text-ink">
        {act && (
          <div className="mb-1 flex items-center gap-1.5 text-[12.5px] font-semibold">
            <ActivityIcon activity={act} />
            {act.label}
            {SERVICE_NAME[act.service] && (
              <span className="flex items-center gap-1 font-normal text-ink-3">
                · <ServiceMark service={act.service} /> {SERVICE_NAME[act.service]}
              </span>
            )}
          </div>
        )}
        {w.busy ? `Working at ${at}: ${w.text}` : w.text || 'Nothing in hand.'}
        <div className="text-[11.5px] text-ink-3">
          {w.busy && w.since ? `since ${fmtClock(w.since)}` : w.ts ? `last worked ${ago(w.ts)}` : 'has not worked yet'}
        </div>
      </div>
      <div>
        <div className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-ink-3">When it works</div>
        <ul className="space-y-0.5 text-ink">
          {w.trigger && <li>· {w.trigger}</li>}
          {w.schedule && <li>· Every day at {w.schedule} (next {fmtClock(w.next_run)})</li>}
          {!w.trigger && !w.schedule && <li>· Only when you start it</li>}
        </ul>
      </div>
      <div>
        <div className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-ink-3">Timeline</div>
        <Timeline id={w.id} color={WORKER_RAMP[w.id]?.[0] ?? 'var(--accent)'} />
      </div>
      <ul className="space-y-1.5">
        {w.abilities.map((a) => (
          <li key={a.text} className="flex items-start gap-2">
            <span className="mt-[6px] h-2 w-2 shrink-0 rounded-full" style={{ background: ABILITY[a.state].dot }} />
            <span className={a.state === 'planned' ? 'text-ink-3' : 'text-ink'}>
              {a.text} <span className="text-[11.5px] text-ink-3">· {ABILITY[a.state].label}</span>
            </span>
          </li>
        ))}
      </ul>
      <div className="grid grid-cols-2 gap-3 border-t border-border pt-3">
        <label className="text-[12px]">
          Model
          <select className={cn(select, 'mt-1 w-full')} value={w.model} onChange={(e) => post('/api/v1/overview/worker', { worker: w.id, model: e.target.value })}>
            {data.models.map((m) => (
              <option key={m} value={m}>
                {m[0].toUpperCase() + m.slice(1)}
              </option>
            ))}
          </select>
        </label>
        <label className="text-[12px]">
          Home machine
          <select className={cn(select, 'mt-1 w-full')} value={w.home} onChange={(e) => post('/api/v1/overview/worker', { worker: w.id, home: e.target.value })}>
            {data.machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <label className="text-[12px]">
          Daily run (empty = none)
          <input type="time" className={cn(select, 'mt-1 w-full')} defaultValue={w.schedule} onBlur={(e) => e.target.value !== w.schedule && post('/api/v1/overview/worker', { worker: w.id, schedule: e.target.value })} />
        </label>
        <label className="flex items-end gap-2 pb-1.5 text-[13px] text-ink">
          <input type="checkbox" checked={w.enabled} onChange={(e) => post('/api/v1/overview/worker', { worker: w.id, enabled: e.target.checked })} />
          Switched on
        </label>
      </div>
    </div>
  )
}

function MachineDetail({ m, post }: { m: Machine; post: (path: string, body: unknown) => void }) {
  const s = m.specs ?? {}
  const [sch, setSch] = useState<Schedule>(m.schedule ?? { enabled: true, start: '03:00', end: '06:00', days: [0, 1, 2, 3, 4, 5, 6], may_wake: true, may_power_off: true })
  const input = 'h-8 rounded-[var(--radius-sm)] border border-border-strong bg-surface px-2 text-[13px] text-ink'
  const facts = [
    s.cores ? `${s.cores} cores` : '',
    s.ram_gb ? `${s.ram_gb} GB memory` : '',
    s.gpu ? `${s.gpu}${s.vram_gb ? `, ${s.vram_used_gb ?? 0} of ${s.vram_gb} GB in use` : ''}${s.gpu_util != null ? `, ${s.gpu_util}% busy` : ''}` : '',
    s.disk_total_gb ? `${s.disk_free_gb} GB free of ${s.disk_total_gb}` : '',
  ].filter(Boolean)
  return (
    <div className="space-y-4 text-[13px] text-ink-2">
      {m.role && <p>{m.role}</p>}
      <div className="rounded-[var(--radius-sm)] bg-surface-2 px-3 py-2">
        <div className="text-ink">{m.online ? m.doing || 'On, idle' : m.seen ? `Off, last seen ${ago(m.seen)}` : 'Off. No node is installed on it yet, so it cannot report.'}</div>
        {m.next && <div className="text-[11.5px] text-ink-3">Next: {m.next}</div>}
      </div>
      {facts.length > 0 && (
        <ul className="space-y-0.5">
          {facts.map((f) => (
            <li key={f}>· {f}</li>
          ))}
        </ul>
      )}
      {m.shares && m.shares.length > 0 && (
        <div>
          <div className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-ink-3">Shares</div>
          <ul className="space-y-2">
            {m.shares.map((s) => {
              const used = s.total_gb ? Math.round((1 - s.free_gb / s.total_gb) * 100) : 0
              return (
                <li key={s.path}>
                  <div className="flex items-baseline justify-between gap-2 text-ink">
                    <span className="flex items-center gap-1.5 font-medium">
                      <span className="h-2 w-2 rounded-full" style={{ background: s.on ? 'var(--ok)' : 'var(--danger)' }} />
                      {s.name}
                    </span>
                    <span className="text-[11.5px] text-ink-3">{s.on ? `${s.free_gb} GB free of ${s.total_gb}` : 'not connected'}</span>
                  </div>
                  {s.on && (
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-hover">
                      <div className="h-full rounded-full" style={{ width: `${used}%`, background: used > 90 ? 'var(--danger)' : used > 75 ? 'var(--warn)' : 'var(--ok)' }} />
                    </div>
                  )}
                  {s.detail && s.on && <div className="mt-0.5 text-[11.5px] text-ink-3">{s.detail}</div>}
                </li>
              )
            })}
          </ul>
        </div>
      )}
      {m.ready && m.ready.length > 0 && (
        <div>
          <div className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-ink-3">Ready for</div>
          <ul className="space-y-1 text-ink">
            {m.ready.map((r) => (
              <li key={r.id} className="flex items-start gap-2">
                <span className="mt-[6px] h-2 w-2 shrink-0 rounded-full" style={{ background: r.state === 'ready' ? 'var(--ok)' : r.state === 'off' ? 'var(--warn)' : 'var(--border-strong)' }} />
                <span>
                  {r.label} <span className="text-[11.5px] text-ink-3">· {r.state === 'ready' ? 'ready' : r.state === 'off' ? 'not right now' : 'not set up'}{r.note ? ` · ${r.note}` : ''}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {m.can && m.can.length > 0 && (
        <div>
          <div className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-ink-3">Can do</div>
          <ul className="space-y-0.5 text-ink">
            {m.can.map((c) => (
              <li key={c}>· {c}</li>
            ))}
          </ul>
        </div>
      )}
      {!m.here && (
        <div className="border-t border-border pt-3">
          <div className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-ink-3">Work hours</div>
          <label className="mb-2 flex items-center gap-2 text-ink">
            <input type="checkbox" checked={sch.enabled} onChange={(e) => setSch({ ...sch, enabled: e.target.checked })} />
            May work by itself during these hours
          </label>
          <div className="flex items-center gap-2">
            <input type="time" className={input} value={sch.start} aria-label="From" onChange={(e) => setSch({ ...sch, start: e.target.value })} />
            <span>to</span>
            <input type="time" className={input} value={sch.end} aria-label="Until" onChange={(e) => setSch({ ...sch, end: e.target.value })} />
          </div>
          <div className="mt-2 flex gap-1">
            {DAYS.map((d, i) => {
              const on = sch.days.includes(i)
              return (
                <button
                  key={d}
                  aria-pressed={on}
                  onClick={() => setSch({ ...sch, days: on ? sch.days.filter((x) => x !== i) : [...sch.days, i].sort() })}
                  className={cn('h-7 w-9 rounded-[var(--radius-sm)] border text-[12px]', on ? 'border-accent bg-accent text-accent-fg' : 'border-border text-ink-3')}
                >
                  {d}
                </button>
              )
            })}
          </div>
          <label className="mt-3 flex items-center gap-2 text-ink">
            <input type="checkbox" checked={sch.may_wake} onChange={(e) => setSch({ ...sch, may_wake: e.target.checked })} />
            Switch it on at the start if there is work
          </label>
          <label className="mt-1 flex items-center gap-2 text-ink">
            <input type="checkbox" checked={sch.may_power_off} onChange={(e) => setSch({ ...sch, may_power_off: e.target.checked })} />
            Switch it off again when the work is done
          </label>
          <Button className="mt-3" variant="primary" size="sm" onClick={() => post('/api/v1/overview/schedule', { machine: m.id, ...sch })}>
            Save work hours
          </Button>
        </div>
      )}
    </div>
  )
}

export function Overview() {
  const toast = useToast()
  const qc = useQueryClient()
  const [open, setOpen] = useState<{ kind: 'machine' | 'worker'; id: string } | null>(null)
  // The editor was dropped on this computer and has not been told which video yet.
  const [pick, setPick] = useState<string>('')
  const [refused, setRefused] = useState('')
  const { data } = useQuery({
    queryKey: ['overview'],
    queryFn: () => api.get<Data>('/api/v1/overview'),
    refetchInterval: 20_000,
  })
  const feed = data ? `${window.location.origin}${data.calendar.path}` : ''

  async function post(path: string, body: unknown, other = false) {
    try {
      const got = await api.post<Data>(path, body)
      // Most posts answer with the whole overview; one that does not just asks for it again.
      if (other) await qc.invalidateQueries({ queryKey: ['overview'] })
      else qc.setQueryData(['overview'], got)
      if (!other) toast.success('Saved.')
    } catch (e) {
      toast.error(String(e))
    }
  }
  async function copy() {
    try {
      if (!(await copyText(feed))) throw new Error('copy failed')
      toast.success('Calendar link copied.')
    } catch {
      toast.error('Could not copy. Select the link and copy it by hand.')
    }
  }
  const machine = open?.kind === 'machine' ? data?.machines.find((m) => m.id === open.id) : undefined
  const worker = open?.kind === 'worker' ? data?.workers.find((w) => w.id === open.id) : undefined

  return (
    <>
      <PageHead title="Overview" />
      <PageBody>
        {!data ? (
          <p className="text-[13px] text-ink-3">Loading…</p>
        ) : (
          <div className="space-y-5">
            <Card className="px-2 py-4">
              <Floor
                data={data}
                onMachine={(id) => setOpen({ kind: 'machine', id })}
                onWorker={(id) => setOpen({ kind: 'worker', id })}
                onDropEditor={(m) => {
                  if (!m) return
                  if (data.edit && data.edit.machine !== m.id && canEdit(m)) {
                    // Mid-edit: the same video moves with the editor to the other computer.
                    void post('/api/v1/edit/start', { machine: m.id, job: data.edit.job }, true).then(() => qc.invalidateQueries({ queryKey: ['edit'] }))
                    return
                  }
                  setRefused(canEdit(m) ? '' : `${m.name} has no DaVinci Resolve, so I cannot edit there. Drop me on a computer that has it.`)
                  setPick(canEdit(m) && !data.edit ? m.id : '')
                }}
              />
            </Card>

            <EditorDesk
              pick={data.machines.find((m) => m.id === pick) ?? null}
              refused={refused}
              machines={data.machines}
              onClose={() => {
                setPick('')
                setRefused('')
              }}
            />

            <Card>
              <CardHeader
                title="Calendar"
                subtitle={`${data.calendar.events} entries`}
                action={
                  <Button size="sm" onClick={copy}>
                    <Copy size={13} /> Copy link
                  </Button>
                }
              />
              <div className="px-4 pb-3.5">
                <input
                  readOnly
                  value={feed}
                  aria-label="Calendar subscription link"
                  onFocus={(e) => e.target.select()}
                  className="h-8 w-full rounded-[var(--radius-sm)] border border-border-strong bg-surface-2 px-2 font-mono text-[12px] text-ink-2"
                />
                {data.calendar.upcoming.length > 0 && (
                  <ul className="mt-3 space-y-1 text-[12.5px] text-ink-2">
                    {data.calendar.upcoming.map((e) => {
                      // Published videos and workflows are facts; everything else can be moved.
                      const movable = !e.id.startsWith('yt-') && !e.id.startsWith('wf-')
                      const applied = (e.history ?? []).filter((h) => h.applied !== false)
                      const last = applied[applied.length - 1]
                      const ignored = (e.history ?? []).filter((h) => h.applied === false && h.ts > (last?.ts ?? 0))
                      return (
                        <li key={e.id} className="flex items-center gap-2">
                          <CalendarDays size={12} className="shrink-0 text-ink-3" />
                          {movable ? (
                            <input
                              type="date"
                              aria-label={`Date of ${e.title}`}
                              defaultValue={e.date}
                              onBlur={(ev) => ev.target.value && ev.target.value !== e.date && post('/api/v1/calendar/move', { id: e.id, date: ev.target.value })}
                              className="h-7 w-[132px] shrink-0 rounded-[var(--radius-sm)] border border-border bg-surface px-1.5 text-[12px] text-ink"
                            />
                          ) : (
                            <span className="w-[132px] shrink-0 pl-1.5 text-ink-3">{e.date}</span>
                          )}
                          <span className="min-w-0 flex-1 truncate text-ink">{e.title}</span>
                          {last && (
                            <span
                              className="shrink-0 text-[11px] text-ink-3"
                              title={(e.history ?? [])
                                .map((h) => `${new Date(h.ts * 1000).toLocaleString()}: ${h.by} set ${h.date}${h.evidence ? ` (${h.evidence})` : ''}${h.applied === false ? ', not applied' : ''}`)
                                .join('\n')}
                            >
                              {last.by === 'you' ? 'moved by you' : 'from mail'}
                              {ignored.length ? ' · kept over an older mail' : ''}
                            </span>
                          )}
                        </li>
                      )
                    })}
                  </ul>
                )}
              </div>
            </Card>
          </div>
        )}
      </PageBody>
      {machine && (
        <Drawer open onClose={() => setOpen(null)} title={machine.name}>
          <MachineDetail key={machine.id} m={machine} post={post} />
        </Drawer>
      )}
      {worker && data && (
        <Drawer open onClose={() => setOpen(null)} title={worker.label}>
          <WorkerDetail w={worker} data={data} post={post} />
        </Drawer>
      )}
    </>
  )
}
