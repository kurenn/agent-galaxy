// The Agent Galaxy tab for the Hermes Webapp and Desktop. Drawing is dashboard/dist/index.js,
// the same component the dashboard and the static site use.
import { createElement as h, useEffect, useState } from 'react'
import { Button, ErrorState, host, PALETTE_AREA, ROUTES_AREA, SIDEBAR_NAV_AREA, useValue } from '@hermes/plugin-sdk'
import '../dashboard/dist/index.js'
import { Galaxy } from './host.js'

const PATH = '/agent-galaxy'
// The first build after a restart reads the whole history: allow far more than the app's 30 s default.
const TIMEOUT_MS = 120000

function Tab({ rest }) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState(null) // { graph } or { failed: true }

  useEffect(() => {
    let live = true
    const failed = () => live && setResult({ failed: true })
    setResult(null)
    rest('/graph', { timeoutMs: TIMEOUT_MS }).then(graph => {
      if (live) Array.isArray(graph?.nodes) ? setResult({ graph }) : failed()
    }, failed)
    return () => {
      live = false
    }
  }, [attempt])

  if (!result) return h('p', { className: 'p-3 text-xs text-muted-foreground' }, 'Mapping the galaxy…')
  if (!result.failed) return h(Galaxy, { graph: result.graph })

  return h(
    'div',
    { className: 'flex h-full items-center justify-center p-6' },
    h(
      ErrorState,
      {
        title: 'The galaxy could not be loaded',
        description:
          'Enable the Agent Galaxy plugin for this agent, then restart the gateway. If it is already enabled, try again: the first map of a long history can take a while.'
      },
      h(Button, { type: 'button', variant: 'outline', onClick: () => setAttempt(n => n + 1) }, 'Retry')
    )
  )
}

function Page({ rest }) {
  // ctx.rest reads the focused chat's agent. Start over when that changes, so one agent's map is
  // never shown as another's.
  const profile = useValue(host.state.profile)
  const owner = useValue(host.state.focusedSessionOwner)

  return h('div', { className: 'h-full' }, h(Tab, { key: `${owner?.connectionId ?? ''}/${profile}`, rest }))
}

export default {
  id: 'agent-galaxy',
  name: 'Agent Galaxy',
  register(ctx) {
    const rest = (path, options) => ctx.rest(path, options)

    ctx.registerMany([
      { id: 'page', area: ROUTES_AREA, data: { path: PATH }, render: () => h(Page, { rest }) },
      { id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: 'Galaxy', codicon: 'sparkle' } },
      {
        id: 'open',
        area: PALETTE_AREA,
        data: {
          id: 'agent-galaxy.open',
          label: 'Open Agent Galaxy',
          keywords: ['galaxy', 'graph', 'map', '3d'],
          run: () => host.navigate(PATH)
        }
      }
    ])
  }
}
