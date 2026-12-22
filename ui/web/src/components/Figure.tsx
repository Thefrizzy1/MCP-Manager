/** A figure standing in the corner of a page that you can talk to. A click opens its speech bubble:
 *  what was said so far, a few things you can say with one click, and a line to type your own.
 *  It knows which video you are on, so the conversation is about that video. */
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Send, X } from 'lucide-react'
import { api } from '@/lib/api'
import { PixelRobot } from '@/components/PixelArt'
import { cn } from '@/lib/cn'

interface Message {
  id: number
  role: 'user' | 'agent' | 'system'
  text: string
}
interface Thread {
  messages: Message[]
  busy: boolean
  queued: number
  waiting_for: string
}

export interface FigureProps {
  /** Which page's figure this is: decides who answers. */
  desk: 'videos' | 'models' | 'film' | 'thumbs'
  /** The robot drawn. */
  who: string
  name: string
  /** A video folder, or nothing for talk about the whole channel. */
  job?: string
  /** Shown next to the name: what the talk is about. */
  about?: string
  /** What it says when nothing was said yet. */
  hello: string
  /** Things to say with one click. A trailing "…" means: put it in the box to finish yourself. */
  options: string[]
  /** Open it from outside (a button on the page), with text already in the box. */
  open?: boolean
  seed?: string
  onOpenChange?: (open: boolean) => void
  /** Stand this far left of the corner, for a second figure on the same page. */
  shift?: number
}

function Face({ who, size = 34 }: { who: string; size?: number }) {
  return (
    <svg viewBox="0 0 70 62" width={size} height={(size * 62) / 70} className="shrink-0" aria-hidden="true">
      <PixelRobot kind={who} x={0} y={0} px={5} active busy={false} />
    </svg>
  )
}

export function Figure({ desk, who, name, job, about, hello, options, open: wanted, seed, onOpenChange, shift = 0 }: FigureProps) {
  const [mine, setMine] = useState(false)
  const open = wanted ?? mine
  const setOpen = (o: boolean) => {
    setMine(o)
    onOpenChange?.(o)
  }
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const qc = useQueryClient()
  const key = ['desk', desk, job ?? 'channel']
  const path = `/api/v1/desk/thread?desk=${desk}&job=${encodeURIComponent(job ?? 'channel')}`
  const { data } = useQuery({ queryKey: key, queryFn: () => api.get<Thread>(path), enabled: open, refetchInterval: open ? 3000 : false })
  const end = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLInputElement>(null)
  const count = data?.messages.length ?? 0
  const waiting = !!data && (data.busy || data.queued > 0)
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest' })
  }, [count, waiting, open])
  useEffect(() => {
    if (open && seed !== undefined) {
      setText(seed)
      box.current?.focus()
    }
  }, [open, seed])

  async function say(t: string) {
    t = t.trim()
    if (!t) return
    setError('')
    setText('')
    try {
      qc.setQueryData(key, await api.post<Thread>('/api/v1/desk/say', { desk, job: job ?? 'channel', text: t }))
    } catch (e) {
      setText(t)
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  function pick(o: string) {
    if (o.endsWith('…')) {
      setText(o.slice(0, -1) + ' ')
      box.current?.focus()
    } else void say(o)
  }

  return (
    <div className={cn('pointer-events-none fixed bottom-4 flex flex-col items-end gap-2', open ? 'z-[61]' : 'z-[60]')} style={{ right: 20 + (open ? 0 : shift) }}>
      {open && (
        <div className="pointer-events-auto flex max-h-[min(560px,calc(100vh-140px))] w-[380px] max-w-[calc(100vw-40px)] flex-col rounded-[16px] rounded-br-[4px] border border-border-strong bg-surface shadow-xl">
          <div className="flex items-center gap-2 border-b border-border px-3.5 py-2">
            <div className="min-w-0 flex-1">
              <div className="text-[13px] font-semibold text-ink">{name}</div>
              <div className="truncate text-[11.5px] text-ink-3">{about || 'The whole channel'}</div>
            </div>
            <button aria-label="Close" onClick={() => setOpen(false)} className="rounded-[var(--radius-sm)] p-1 text-ink-3 hover:bg-surface-hover hover:text-ink">
              <X size={15} />
            </button>
          </div>
          <div className="min-h-[120px] flex-1 space-y-2 overflow-y-auto px-3.5 py-3">
            {count === 0 && <div className="max-w-[88%] rounded-[14px] rounded-bl-[4px] bg-surface-2 px-3 py-2 text-[13px] leading-relaxed text-ink">{hello}</div>}
            {data?.messages.map((m) =>
              m.role === 'system' ? (
                <div key={m.id} className="py-0.5 text-center text-[11.5px] text-ink-3">{m.text}</div>
              ) : (
                <div key={m.id} className={cn('flex', m.role === 'user' && 'justify-end')}>
                  <div className={cn('max-w-[88%] whitespace-pre-wrap rounded-[14px] px-3 py-2 text-[13px] leading-relaxed', m.role === 'user' ? 'rounded-br-[4px] bg-accent text-accent-fg' : 'rounded-bl-[4px] bg-surface-2 text-ink')}>{m.text}</div>
                </div>
              ),
            )}
            {waiting && (
              <div className="max-w-[88%] rounded-[14px] rounded-bl-[4px] bg-surface-2 px-3 py-2 text-[13px] text-ink-3">
                <span className="stage-live">{data?.busy ? 'thinking…' : data?.waiting_for || 'on my way…'}</span>
              </div>
            )}
            {error && <div className="rounded-[10px] border border-warn/50 px-3 py-2 text-[12.5px] text-ink">{error}</div>}
            <div ref={end} />
          </div>
          {!waiting && (
            <div className="flex flex-wrap gap-1.5 px-3.5 pb-2">
              {options.map((o) => (
                <button key={o} onClick={() => pick(o)} className="rounded-full border border-border-strong px-2.5 py-1 text-[12px] text-ink hover:border-accent hover:bg-accent-weak">
                  {o}
                </button>
              ))}
            </div>
          )}
          <form className="flex items-center gap-2 border-t border-border px-3 py-2.5" onSubmit={(e) => { e.preventDefault(); void say(text) }}>
            <input ref={box} value={text} onChange={(e) => setText(e.target.value)} placeholder={`Say something to ${name}…`} aria-label={`Message to ${name}`} className="h-9 min-w-0 flex-1 rounded-[var(--radius-sm)] border border-border-strong bg-surface px-3 text-[13px] text-ink" />
            <button type="submit" disabled={!text.trim()} aria-label="Send" className="flex h-9 w-9 items-center justify-center rounded-[var(--radius-sm)] bg-accent text-accent-fg disabled:opacity-40">
              <Send size={14} />
            </button>
          </form>
        </div>
      )}
      <button onClick={() => setOpen(!open)} aria-label={`Talk to ${name}`} aria-expanded={open} title={`Talk to ${name}`} className="pointer-events-auto group flex items-end gap-1">
        {!open && <span className="mb-7 rounded-[12px] rounded-br-[3px] border border-border-strong bg-surface px-2.5 py-1 text-[12px] text-ink shadow-md group-hover:border-accent">{waiting ? '…' : shift ? name : 'Talk to me'}</span>}
        <span className={cn('rounded-[12px] p-1 transition-transform group-hover:-translate-y-0.5', !open && 'px-bob')}>
          <Face who={who} size={58} />
        </span>
      </button>
    </div>
  )
}
