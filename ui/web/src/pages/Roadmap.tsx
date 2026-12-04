import { PageHead, PageBody } from '@/components/PageHead'
import { Card, CardHeader } from '@/components/ui/Card'
import { cn } from '@/lib/cn'

type Status = 'built' | 'partial' | 'todo'
interface Item {
  name: string
  status: Status
  note?: string
}

/** What the studio can do, what is half there and what is still to build.
 *  Edit this list when something ships: it is the one place that says so. */
const AREAS: { area: string; items: Item[] }[] = [
  {
    area: 'Overview',
    items: [
      { name: 'Machines with live resources, agents at the machine they work on', status: 'built' },
      { name: 'Robots walk between machines, work animations and service badges', status: 'partial', note: 'First version. Agents report what they do only when their brief tells them to.' },
      { name: 'Calendar feed, moving dates by hand, change history', status: 'built' },
      { name: 'Per-machine work hours and wake-on-LAN', status: 'partial', note: 'The Windows PC must run its node at boot and allow wake in BIOS and adapter settings.' },
    ],
  },
  {
    area: 'Videos',
    items: [
      { name: 'Job board over the video folders, stages, Add an idea, Chat per video', status: 'built' },
      { name: 'Matching folders to uploaded YouTube videos, with a manual pick', status: 'partial', note: 'Stricter matching is new: check each match once.' },
      { name: 'Organiser that archives published videos', status: 'built' },
      { name: 'Thumbnail Maker rendering real drafts', status: 'partial', note: 'Renders on the GPU server; not yet verified end to end on a real video.' },
      { name: 'Thumbnail drawing workspace', status: 'todo' },
      { name: 'Shorts: making and publishing as a split page', status: 'todo' },
      { name: 'Publisher uploading through the YouTube API', status: 'todo' },
    ],
  },
  {
    area: 'Filming and editing',
    items: [
      { name: 'Teleprompter on the tablet: upload, remote control from the Mac, replay', status: 'built' },
      { name: 'Hardware remote for the teleprompter', status: 'partial', note: 'Key and media remotes can be learned; an app-only remote may not work.' },
      { name: 'Screen recording on the Windows PC (OBS) started by an agent', status: 'todo' },
      { name: 'Editor: cutting, timeline, partial re-edits in DaVinci Resolve', status: 'todo' },
      { name: 'Motion graphics with Remotion: bundle and render', status: 'todo' },
    ],
  },
  {
    area: 'Workflow Maker',
    items: [
      { name: 'Nightly lab: build, critique, publish to GitHub and Hugging Face after approval', status: 'built' },
      { name: 'Queue order by drag and drop, Make a video from a tested model', status: 'built' },
      { name: 'Second test on the 12 GB card', status: 'partial', note: 'Works when the Windows node runs; tests wait in its queue until then.' },
      { name: 'Keep image-lab queue free of LLMs and node names from the Trend Radar', status: 'todo' },
      { name: 'CivitAI publishing', status: 'todo' },
    ],
  },
  {
    area: 'System',
    items: [
      { name: 'Permissions: allow, ask, never, per action', status: 'built' },
      { name: 'One Settings page for everything', status: 'todo' },
      { name: 'Agents reading the other Claude chats', status: 'todo' },
      { name: 'Faster deploys (build without waiting for the test job)', status: 'todo' },
    ],
  },
]

const LOOK: Record<Status, { label: string; dot: string }> = {
  built: { label: 'Built', dot: 'bg-ok' },
  partial: { label: 'Partly', dot: 'bg-warn' },
  todo: { label: 'To build', dot: 'bg-border-strong' },
}

export function Roadmap() {
  const all = AREAS.flatMap((a) => a.items)
  const count = (s: Status) => all.filter((i) => i.status === s).length
  return (
    <>
      <PageHead title="Roadmap" subtitle={`${count('built')} built · ${count('partial')} partly · ${count('todo')} to build`} />
      <PageBody>
        <div className="grid gap-4 lg:grid-cols-2">
          {AREAS.map((a) => (
            <Card key={a.area}>
              <CardHeader title={a.area} />
              <ul className="px-4 pb-3">
                {a.items.map((i) => (
                  <li key={i.name} className="flex gap-2.5 border-t border-border py-2 text-[13px] first:border-t-0">
                    <span className={cn('mt-1.5 h-2 w-2 shrink-0 rounded-full', LOOK[i.status].dot)} />
                    <span className="min-w-0 flex-1">
                      <span className={i.status === 'todo' ? 'text-ink-2' : 'text-ink'}>{i.name}</span>
                      {i.note && <span className="block text-[12px] text-ink-3">{i.note}</span>}
                    </span>
                    <span className="shrink-0 text-[11.5px] text-ink-3">{LOOK[i.status].label}</span>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      </PageBody>
    </>
  )
}
