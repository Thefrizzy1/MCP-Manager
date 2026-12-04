import { useRoute } from '@/lib/router'
import { ErrorBoundary } from '@/components/ErrorBoundary'
import { Shell } from '@/components/Shell'
import { Dashboard } from '@/pages/Dashboard'
import { Connections } from '@/pages/Connections'
import { Discover } from '@/pages/Discover'
import { Trends } from '@/pages/Trends'
import { Jobs } from '@/pages/Jobs'
import { Chat } from '@/pages/Chat'
import { Film } from '@/pages/Film'
import { Prompter } from '@/pages/Prompter'
import { Roadmap } from '@/pages/Roadmap'
import { Overview } from '@/pages/Overview'
import { Models } from '@/pages/Models'
import { Permissions } from '@/pages/Permissions'
import { Agents } from '@/pages/Agents'
import { Files } from '@/pages/Files'
import { Settings } from '@/pages/Settings'
import { Placeholder } from '@/pages/Placeholder'

function renderPage(route: string) {
  switch (route) {
    case 'dashboard':
      return <Dashboard />
    case 'connections':
      return <Connections />
    case 'discover':
      return <Discover />
    case 'trends':
      return <Trends />
    case 'overview':
      return <Overview />
    case 'jobs':
      return <Jobs />
    case 'chat':
      return <Chat />
    case 'film':
      return <Film />
    case 'models':
      return <Models />
    case 'permissions':
      return <Permissions />
    case 'agents':
      return <Agents />
    case 'files':
      return <Files />
    case 'roadmap':
      return <Roadmap />
    case 'settings':
      return <Settings />
    default:
      return <Placeholder route={route} />
  }
}

const TITLES: Record<string, string> = {
  dashboard: 'The dashboard',
  connections: 'Connections',
  discover: 'Discover',
  trends: 'Trends',
  overview: 'Overview',
  jobs: 'YouTube Studio',
  chat: 'Chat',
  film: 'Film',
  models: 'Workflow Maker',
  permissions: 'Permissions',
  agents: 'Runs',
  files: 'Files',
  roadmap: 'Roadmap',
  settings: 'Settings',
}

export function App() {
  const route = useRoute()
  // The teleprompter owns the whole screen: no sidebar, no banners.
  if (route === 'prompter')
    return (
      <ErrorBoundary label="Teleprompter">
        <Prompter />
      </ErrorBoundary>
    )
  return (
    <Shell route={route}>
      {/* Keyed by route: the boundary resets when you navigate away, so a page
          that threw once does not latch and break every page after it. */}
      <ErrorBoundary key={route} label={TITLES[route]}>
        {renderPage(route)}
      </ErrorBoundary>
    </Shell>
  )
}
