// Plutus Film for Stream Deck: keys that press the film station's buttons on this Mac, and show what it is doing.
// The record key turns red with the running time while a take records; the play key shows whether the teleprompter runs.
const STATION = 'http://localhost:8798'
const DECK = { record: 'toggle', toggle: 'prompter-toggle', back: 'prompter-back', next: 'prompter-next', restart: 'prompter-restart',
  slower: 'prompter-slower', faster: 'prompter-faster', smaller: 'prompter-smaller', bigger: 'prompter-bigger' }
let ws = null
const keys = {} // context -> which action sits on that key
const send = (event, context, payload) => ws && ws.readyState === 1 && ws.send(JSON.stringify({ event, context, payload }))
const clock = (s) => Math.floor(s / 60) + ':' + String(Math.floor(s) % 60).padStart(2, '0')

async function press(action, context) {
  try {
    const r = await fetch(`${STATION}/deck/${DECK[action]}?key=${encodeURIComponent(window.PLUTUS_KEY)}`)
    if (!r.ok) throw new Error(String(r.status))
    look()
  } catch {
    send('showAlert', context) // the station is not running, or refused (camera or microphone missing)
  }
}

let last = ''
async function look() {
  let s = null
  try {
    s = await (await fetch(`${STATION}/status?key=${encodeURIComponent(window.PLUTUS_KEY)}`)).json()
  } catch { /* the station is off: keys go back to idle */ }
  for (const [context, action] of Object.entries(keys)) {
    if (action === 'record') {
      const on = !!(s && s.recording)
      const title = on ? clock(s.seconds) + (s.rolling ? '' : '\nno cam') : s ? (s.blocked ? 'not ready' : '') : 'off'
      const now = context + on + title
      send('setState', context, { state: on ? 1 : 0 })
      send('setTitle', context, { title })
      last = now
    } else if (action === 'toggle') {
      const playing = !!(s && s.prompter && s.prompter.playing)
      send('setState', context, { state: playing ? 1 : 0 })
      send('setTitle', context, { title: s && s.prompter && s.prompter.percent != null && s.prompter.state === 'ready' ? s.prompter.percent + '%' : '' })
    }
  }
}

// Stream Deck calls this when it loads the plugin.
function connectElgatoStreamDeckSocket(port, uuid, registerEvent) {
  ws = new WebSocket('ws://127.0.0.1:' + port)
  ws.onopen = () => ws.send(JSON.stringify({ event: registerEvent, uuid }))
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data)
    const action = (m.action || '').replace('com.plutus.film.', '')
    if (m.event === 'willAppear') { keys[m.context] = action; look() }
    else if (m.event === 'willDisappear') delete keys[m.context]
    else if (m.event === 'keyDown' && DECK[action]) press(action, m.context)
  }
  setInterval(look, 1000)
}
