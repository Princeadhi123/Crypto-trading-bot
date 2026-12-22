import { useEffect, useRef, useCallback, useState } from 'react'
import { getAuthToken } from '../auth'

export function useWebSocket(onMessage, enabled = true) {
  const socketRef = useRef(null)
  const [isConnected, setIsConnected] = useState(false)
  const reconnectTimeoutRef = useRef(null)
  const onMessageRef = useRef(onMessage)
  const isMountedRef = useRef(true)
  onMessageRef.current = onMessage

  const connect = useCallback(() => {
    if (!isMountedRef.current) return
    if (!enabled) return
    // Use the same host/protocol as the page — routes through Vite proxy in dev,
    // works correctly in any deployed environment without hardcoding a port.
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const baseUrl = `${protocol}//${window.location.host}/ws`
    // The token goes in a header, not in the URL: URLs end up in server logs.
    // Without a login (local use) there is no token to send.
    const token = getAuthToken()
    const socket = new WebSocket(baseUrl, token ? ['cryptobot', token] : ['cryptobot'])
    socketRef.current = socket

    socket.onopen = () => {
      setIsConnected(true)
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current)
      }
    }

    socket.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data)
        onMessageRef.current(parsed)
      } catch (e) {
        // ignore malformed messages
      }
    }

    socket.onclose = () => {
      setIsConnected(false)
      // Only schedule reconnect if still mounted — prevents leak after unmount
      if (isMountedRef.current && enabled) {
        reconnectTimeoutRef.current = setTimeout(connect, 3000)
      }
    }

    socket.onerror = () => {
      socket.close()
    }
  }, [enabled])

  useEffect(() => {
    isMountedRef.current = true
    if (enabled) {
      connect()
    }
    const pingInterval = setInterval(() => {
      if (socketRef.current?.readyState === WebSocket.OPEN) {
        socketRef.current.send(JSON.stringify({ action: 'ping' }))
      }
    }, 20000)

    return () => {
      isMountedRef.current = false
      clearInterval(pingInterval)
      if (reconnectTimeoutRef.current) clearTimeout(reconnectTimeoutRef.current)
      socketRef.current?.close()
    }
  }, [connect, enabled])

  return { isConnected }
}
