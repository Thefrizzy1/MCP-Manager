/** The radar as one picture, for looking: how hot a model is against how many creators already
 *  covered it. Top left is the hot zone (wanted, hardly covered). Nothing here starts anything. */
import { useState } from 'react'
import { ago, type Candidate } from './types'

const W = 860
const H = 420
const PAD = { l: 46, r: 18, t: 16, b: 40 }

export function HeatMap({ rows, threshold }: { rows: Candidate[]; threshold: number }) {
  const [over, setOver] = useState<string | null>(null)
  const shown = rows.filter((c) => c.status !== 'dismissed')
  const cov = (c: Candidate) => c.score.creator_videos_10d ?? 0
  const maxCov = Math.max(6, ...shown.map(cov))
  const quiet = 2 // up to this many videos in ten days still counts as hardly covered
  const x = (v: number) => PAD.l + (v / maxCov) * (W - PAD.l - PAD.r)
  const y = (v: number) => PAD.t + (1 - Math.min(100, v) / 100) * (H - PAD.t - PAD.b)
  // Same place for several models: fan them out a little so none hides another.
  const seen = new Map<string, number>()
  const pts = [...shown]
    .sort((a, b) => b.hot - a.hot)
    .map((c) => {
      const key = `${cov(c)}|${Math.round(c.hot / 4)}`
      const n = seen.get(key) ?? 0
      seen.set(key, n + 1)
      return { c, px: x(cov(c)) + (n % 3) * 13 - (n ? 6 : 0), py: y(c.hot) + Math.floor(n / 3) * 13, zone: c.hot >= threshold && cov(c) <= quiet }
    })
  const named = new Set([...pts.filter((p) => p.zone), ...pts.slice(0, 7)].map((p) => p.c.slug))
  const tip = pts.find((p) => p.c.slug === over)
  const ticks = Array.from(new Set([0, quiet, Math.round(maxCov / 2), maxCov])).sort((a, b) => a - b)

  return (
    <div className="rounded-[var(--radius)] border border-border bg-surface p-3">
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Models by how hot they are and how many creators covered them in the last ten days">
          <rect x={x(0)} y={y(100)} width={x(quiet) - x(0) + 10} height={y(threshold) - y(100)} rx={8} style={{ fill: 'var(--accent)' }} opacity={0.1} />
          <text x={x(0) + 8} y={y(100) + 16} style={{ fill: 'var(--accent)', fontSize: 11, fontWeight: 600, letterSpacing: '0.05em' }}>
            HOT ZONE · wanted, hardly covered
          </text>
          {[0, 25, 50, 75, 100].map((v) => (
            <g key={v}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} style={{ stroke: 'var(--border)' }} strokeWidth={1} />
              <text x={PAD.l - 8} y={y(v) + 4} textAnchor="end" style={{ fill: 'var(--ink-3)', fontSize: 11 }}>{v}</text>
            </g>
          ))}
          <line x1={PAD.l} x2={W - PAD.r} y1={y(threshold)} y2={y(threshold)} style={{ stroke: 'var(--ink-3)' }} strokeWidth={1} strokeDasharray="4 4" />
          {ticks.map((v) => (
            <text key={v} x={x(v)} y={H - PAD.b + 16} textAnchor="middle" style={{ fill: 'var(--ink-3)', fontSize: 11 }}>{v}</text>
          ))}
          <text x={(PAD.l + W - PAD.r) / 2} y={H - 6} textAnchor="middle" style={{ fill: 'var(--ink-3)', fontSize: 11 }}>
            videos by other creators in the last 10 days →
          </text>
          <text x={12} y={(PAD.t + H - PAD.b) / 2} textAnchor="middle" transform={`rotate(-90 12 ${(PAD.t + H - PAD.b) / 2})`} style={{ fill: 'var(--ink-3)', fontSize: 11 }}>
            how hot (0 to 100) →
          </text>
          {pts.map((p) => (
            <g key={p.c.slug} onMouseEnter={() => setOver(p.c.slug)} onMouseLeave={() => setOver(null)} onFocus={() => setOver(p.c.slug)} onBlur={() => setOver(null)} tabIndex={0} aria-label={`${p.c.name}: hot ${Math.round(p.c.hot)}, ${cov(p.c)} videos`}>
              <circle cx={p.px} cy={p.py} r={14} fill="transparent" />
              <circle cx={p.px} cy={p.py} r={over === p.c.slug ? 8 : 6} style={{ fill: 'var(--accent)', stroke: 'var(--surface)' }} strokeWidth={2} opacity={p.zone || over === p.c.slug ? 1 : 0.6} />
              {named.has(p.c.slug) && (
                <text x={p.px > W - 170 ? p.px - 11 : p.px + 11} y={p.py + 4} textAnchor={p.px > W - 170 ? 'end' : 'start'} style={{ fill: 'var(--ink)', fontSize: 11.5, fontWeight: p.zone ? 600 : 400, paintOrder: 'stroke', stroke: 'var(--surface)', strokeWidth: 3 }}>
                  {p.c.name.length > 26 ? p.c.name.slice(0, 25) + '…' : p.c.name}
                </text>
              )}
            </g>
          ))}
        </svg>
        {tip && (
          <div className="pointer-events-none absolute z-10 w-[230px] rounded-[var(--radius-sm)] border border-border-strong bg-surface p-2.5 text-[12px] text-ink-2 shadow-lg" style={{ left: `min(calc(100% - 240px), ${(tip.px / W) * 100}%)`, top: `calc(${(tip.py / H) * 100}% + 14px)` }}>
            <div className="text-[13px] font-semibold text-ink">{tip.c.name}</div>
            <div>Hot {Math.round(tip.c.hot)} · {tip.c.stage}</div>
            <div>{cov(tip.c)} videos by others in 10 days{tip.c.score.lowvram_videos_10d ? `, ${tip.c.score.lowvram_videos_10d} on low VRAM` : ''}</div>
            <div>{tip.c.score.threads_7d ?? 0} threads this week · first seen {ago(tip.c.first_ts)}</div>
          </div>
        )}
      </div>
      <table className="mt-2 w-full text-[12.5px]">
        <thead className="text-left text-[11px] uppercase tracking-wide text-ink-3">
          <tr>
            <th className="px-2 py-1.5">Model</th>
            <th className="px-2 py-1.5 text-right">Hot</th>
            <th className="px-2 py-1.5">Stage</th>
            <th className="px-2 py-1.5 text-right">Covered (10d)</th>
            <th className="hidden px-2 py-1.5 text-right md:table-cell">Threads (7d)</th>
            <th className="hidden px-2 py-1.5 md:table-cell">First seen</th>
          </tr>
        </thead>
        <tbody>
          {pts.slice(0, 40).map((p) => (
            <tr key={p.c.slug} onMouseEnter={() => setOver(p.c.slug)} onMouseLeave={() => setOver(null)} className={over === p.c.slug ? 'bg-surface-hover' : undefined}>
              <td className="px-2 py-1.5 text-ink">
                {p.zone && <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-accent" title="In the hot zone" />}
                {p.c.name}
              </td>
              <td className="px-2 py-1.5 text-right tabular-nums text-ink">{Math.round(p.c.hot)}</td>
              <td className="px-2 py-1.5 text-ink-2">{p.c.stage}</td>
              <td className="px-2 py-1.5 text-right tabular-nums text-ink-2">{cov(p.c)}</td>
              <td className="hidden px-2 py-1.5 text-right tabular-nums text-ink-2 md:table-cell">{p.c.score.threads_7d ?? 0}</td>
              <td className="hidden px-2 py-1.5 text-ink-3 md:table-cell">{ago(p.c.first_ts)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
