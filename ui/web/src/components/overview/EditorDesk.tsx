/** The Senior Editor's chat. It appears once the editor is dropped on a computer: first it asks
 *  which video, then it says what holds it up (computer off, DaVinci closed, bridge off, an error)
 *  until it can start, and from there it is the conversation about the cut. */
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Send, X } from 'lucide-react'
import { api } from '@/lib/api'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { PixelRobot } from '@/components/PixelArt'
import { cn } from '@/lib/cn'
import type { Machine } from './types'

interface Message {
  id: number
  role: 'user' | 'agent' | 'system'
  text: string
  ts: number
}
interface EditState {
  edit: { id: number; job: string; machine: string; machine_name: string; title: string } | null
  messages: Message[]
  busy: boolean
  queued?: number
  blocker: { code: string; text: string } | null
}
interface Video {
  id: string
  title: string
  before: boolean
  filmed: boolean
}

function Face() {
  return (
    <svg viewBox="0 0 60 62" width={34} height={35} className="shrink-0" aria-hidden="true">
      <PixelRobot kind="editor" x={0} y={0} px={5} active busy={false} />
    </svg>
  )
}

function Bubble({ who, children, tone }: { who: 'editor' | 'you' | 'note'; children: React.ReactNode; tone?: 'warn' }) {
  if (who === 'note') return <div className="py-0.5 text-center text-[11.5px] text-ink-3">{children}</div>
  return (
    <div className={cn('flex items-end gap-2', who === 'you' && 'flex-row-reverse')}>
      {who === 'editor' && <Face />}
      <div
        className={cn(
          'max-w-[78%] whitespace-pre-wrap rounded-[14px] px-3 py-2 text-[13px] leading-relaxed',
          who === 'you' ? 'rounded-br-[4px] bg-accent text-accent-fg' : 'rounded-bl-[4px] bg-surface-2 text-ink',
          tone === 'warn' && 'border border-warn/50',
        )}
      >
        {children}
      </div>
    </div>
  )
}

export function EditorDesk({ pick, refused, machines, onClose }: { pick: Machine | null; refused: string; machines: Machine[]; onClose: () => void }) {
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const { data } = useQuery({ queryKey: ['edit'], queryFn: () => api.get<EditState>('/api/v1/edit'), refetchInterval: 2500 })
  const videos = useQuery({ queryKey: ['edit-videos'], queryFn: () => api.get<{ videos: Video[] }>('/api/v1/edit/videos'), enabled: !!pick && !data?.edit })
  const end = useRef<HTMLDivElement>(null)
  const edit = data?.edit
  const count = data?.messages.length ?? 0
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest' })
  }, [count, data?.busy, data?.blocker?.code, pick?.id])

  async function call(path: string, body?: unknown) {
    setError('')
    try {
      qc.setQueryData(['edit'], await api.post<EditState>(path, body))
      qc.invalidateQueries({ queryKey: ['overview'] })
      return true
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return false
    }
  }
  async function say() {
    const t = text.trim()
    if (!t) return
    setText('')
    if (!(await call('/api/v1/edit/say', { text: t }))) setText(t)
  }

  if (!edit && !pick && !refused) return null
  const where = edit ? machines.find((m) => m.id === edit.machine) : pick
  // What stands in the way before a video is even chosen, from what the computer last reported.
  const early = !edit && pick ? (!pick.online ? `${pick.name} is off or asleep right now. Pick the video anyway and I start when it is on.` : !pick.resolve?.ready ? `Heads up: DaVinci is not reachable on ${pick.name} yet. Pick the video and I tell you what to switch on.` : '') : ''

  return (
    <Card>
      <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
        <span className={cn('h-2 w-2 rounded-full', edit ? (data?.blocker ? 'bg-warn' : 'bg-ok') : 'bg-border-strong')} />
        <h3 className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink">
          Senior Editor{edit ? ` · ${edit.title}` : ''}
          {where && <span className="font-normal text-ink-3"> · at {where.name}</span>}
        </h3>
        {edit ? (
          <Button size="sm" onClick={() => call('/api/v1/edit/done').then((ok) => ok && onClose())}>
            <Check size={13} /> Done
          </Button>
        ) : (
          <Button size="icon-sm" variant="ghost" aria-label="Send the editor back" onClick={onClose}>
            <X size={14} />
          </Button>
        )}
      </div>
      <div className="max-h-[420px] space-y-2 overflow-y-auto px-4 py-3">
        {!edit && refused && <Bubble who="editor" tone="warn">{refused}</Bubble>}
        {!edit && pick && (
          <>
            <Bubble who="editor">I am at {pick.name}. Which video should I edit?</Bubble>
            {early && <Bubble who="editor" tone="warn">{early}</Bubble>}
            <div className="flex flex-wrap gap-1.5 pl-[42px]">
              {videos.isLoading && <span className="text-[12px] text-ink-3">Looking at the open folders…</span>}
              {(videos.data?.videos ?? []).map((v) => (
                <button
                  key={v.id}
                  onClick={() => call('/api/v1/edit/start', { machine: pick.id, job: v.id })}
                  className="rounded-full border border-border-strong bg-surface px-3 py-1.5 text-left text-[12.5px] text-ink hover:border-accent hover:bg-accent-weak"
                >
                  {v.title}
                  {v.before ? <span className="text-ink-3"> · been here</span> : v.filmed ? <span className="text-ink-3"> · filmed</span> : null}
                </button>
              ))}
              {videos.data && videos.data.videos.length === 0 && <span className="text-[12px] text-ink-3">No open video folders on the NAS.</span>}
            </div>
          </>
        )}
        {edit &&
          data!.messages.map((m) =>
            m.role === 'system' && !m.text.startsWith('Something') && !m.text.includes('Claude') ? (
              <Bubble key={m.id} who="note">{m.text}</Bubble>
            ) : (
              <Bubble key={m.id} who={m.role === 'user' ? 'you' : 'editor'} tone={m.role === 'system' ? 'warn' : undefined}>
                {m.text}
              </Bubble>
            ),
          )}
        {edit && data?.blocker && <Bubble who="editor" tone="warn">{data.blocker.text}</Bubble>}
        {edit && !data?.blocker && (data?.busy || (data?.queued ?? 0) > 0) && (
          <Bubble who="editor">
            <span className="stage-live text-ink-3">{data?.busy ? 'working…' : 'starting…'}</span>
          </Bubble>
        )}
        {error && <Bubble who="editor" tone="warn">{error}</Bubble>}
        <div ref={end} />
      </div>
      {edit && (
        <form
          className="flex items-center gap-2 border-t border-border px-3 py-2.5"
          onSubmit={(e) => {
            e.preventDefault()
            void say()
          }}
        >
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Tell the editor what to do…"
            aria-label="Message to the editor"
            className="h-9 min-w-0 flex-1 rounded-[var(--radius-sm)] border border-border-strong bg-surface px-3 text-[13px] text-ink"
          />
          <Button type="submit" variant="primary" size="sm" disabled={!text.trim()}>
            <Send size={13} /> Send
          </Button>
        </form>
      )}
    </Card>
  )
}
