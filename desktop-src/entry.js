// The Agent Galaxy tab for the Hermes Webapp and Desktop. Drawing is dashboard/dist/index.js,
// the same component the dashboard and the static site use.
import { createElement as h, useEffect, useState } from 'react'
import { Button, ErrorState, host, PALETTE_AREA, ROUTES_AREA, SIDEBAR_NAV_AREA, useValue } from '@hermes/plugin-sdk'
import '../dashboard/dist/index.js'
import { Galaxy } from './host.js'

const PATH = '/agent-galaxy'
// The first build after a restart reads the whole history: allow far more than the app's 30 s default.
const TIMEOUT_MS = 120000

// The full-page message, for a failed load and for a chat with no known agent.
function notice(title, description, action) {
  return h(
    'div',
    { className: 'flex h-full items-center justify-center p-6' },
    h(ErrorState, { title, description }, action)
  )
}

// Names the agent ctx.rest reads for, or null with no known owner. A draft's owner names no
// connection, and ctx.rest uses the window's then.
const scopeOf = (owner, connectionId) => (owner ? `${owner.connectionId || connectionId || ''}/${owner.profile}` : null)

function Tab({ rest, scope }) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState(null) // { graph } or { failed: true }

  useEffect(() => {
    let live = true
    let timer
    const failed = () => live && setResult({ failed: true })
    // ctx.rest reads the owner as it is called. It can differ from this render's with no remount to
    // follow (A -> B -> A within one commit), so ask only while it matches, else look again.
    const load = () => {
      if (scopeOf(host.state.focusedSessionOwner.get(), host.state.connectionId.get()) !== scope) {
        timer = setTimeout(load)
        return
      }
      rest('/graph', { timeoutMs: TIMEOUT_MS }).then(graph => {
        if (live) Array.isArray(graph?.nodes) ? setResult({ graph }) : failed()
      }, failed)
    }
    setResult(null)
    load()
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [attempt])

  if (!result) return h('p', { className: 'p-3 text-xs text-muted-foreground' }, 'Mapping the galaxy…')
  if (!result.failed) return h(Galaxy, { graph: result.graph })

  return notice(
    'The galaxy could not be loaded',
    'Enable the Agent Galaxy plugin for this agent, then restart the gateway. If it is already enabled, try again: the first map of a long history can take a while.',
    h(Button, { type: 'button', variant: 'outline', onClick: () => setAttempt(n => n + 1) }, 'Retry')
  )
}

function Page({ rest }) {
  // ctx.rest goes to the focused chat's owner. A new owner gets a new Tab, so one agent's map is
  // never shown as another's. With no known owner it would read the window's own agent: ask nothing.
  const scope = scopeOf(useValue(host.state.focusedSessionOwner), useValue(host.state.connectionId))

  return h(
    'div',
    { className: 'h-full' },
    scope
      ? h(Tab, { key: scope, rest, scope })
      : notice('Hermes cannot tell which agent this chat belongs to', 'Open another chat or start a new one.')
  )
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
