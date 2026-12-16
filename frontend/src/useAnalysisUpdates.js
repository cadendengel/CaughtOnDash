import { useEffect, useRef } from 'react'

// Live analysis updates.
//
// Entirely optional: if the socket cannot open -- an older deployment still
// served by WSGI, a network that blocks WebSockets -- the site behaves as it
// always has and needs a reload to show new state. Nothing here is allowed to
// surface an error to the user over what is a progressive enhancement.
//
// onUpdate receives each {type: 'analysis', video_id, ...} message. It is kept
// in a ref so a new handler on every render does not reopen the socket: the
// connection depends on apiBase only.
export function useAnalysisUpdates(apiBase, onUpdate) {
  const onUpdateRef = useRef(onUpdate)

  // Written in an effect, never during render (react-hooks `refs` rule).
  useEffect(() => {
    onUpdateRef.current = onUpdate
  })

  useEffect(() => {
    if (!apiBase) {
      return undefined
    }

    let socket
    let reconnectTimer
    let closedByUs = false
    let backoffMs = 1000

    const connect = () => {
      let url
      try {
        url = new URL(apiBase)
      } catch {
        return
      }

      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
      url.pathname = '/ws/analysis/'

      try {
        socket = new WebSocket(url.toString())
      } catch {
        return
      }

      socket.onmessage = (event) => {
        try {
          const update = JSON.parse(event.data)
          if (update && update.type === 'analysis' && update.video_id) {
            onUpdateRef.current(update)
          }
        } catch {
          // A message we cannot parse is not worth breaking the page over.
        }
      }

      socket.onopen = () => {
        backoffMs = 1000
      }

      socket.onclose = () => {
        if (closedByUs) {
          return
        }

        // Back off up to 30s. A deployment without WebSockets would otherwise
        // reconnect forever at full speed.
        reconnectTimer = window.setTimeout(connect, backoffMs)
        backoffMs = Math.min(backoffMs * 2, 30000)
      }
    }

    connect()

    return () => {
      closedByUs = true
      window.clearTimeout(reconnectTimer)
      socket?.close()
    }
  }, [apiBase])
}
