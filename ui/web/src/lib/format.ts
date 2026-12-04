export function fmtSize(n?: number): string {
  let x = n || 0
  const u = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  while (x >= 1024 && i < u.length - 1) {
    x /= 1024
    i++
  }
  return x.toFixed(i ? 1 : 0) + ' ' + u[i]
}

export function fmtTime(mtime?: number): string {
  if (!mtime) return ''
  try {
    return new Date(mtime * 1000).toLocaleString()
  } catch {
    return ''
  }
}

/** "5 min ago", from a unix time in seconds. */
export function ago(ts?: number) {
  if (!ts) return 'never'
  const m = Math.floor((Date.now() / 1000 - ts) / 60)
  return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.floor(m / 60)} h ago` : `${Math.floor(m / 1440)} d ago`
}
