import { useCallback, useEffect, useRef, useState } from 'react'

import {
  getSystemStatus,
  parseApiError,
  type SystemStatus,
} from '@/api'

/**
 * Polls the local server's status endpoint. Errors are kept separately so the
 * UI can show "local server unreachable" without discarding the last status.
 */
export function useSystemStatus(pollMs = 15000) {
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const mountedRef = useRef(true)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const data = await getSystemStatus(signal)
      if (!signal?.aborted && mountedRef.current) {
        setStatus(data)
        setError('')
      }
    } catch (err: unknown) {
      if (!signal?.aborted && mountedRef.current) {
        setError(
          parseApiError(err, 'Unable to read server status.').message,
        )
      }
    } finally {
      if (!signal?.aborted && mountedRef.current) {
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') {
        void load()
      }
    }, pollMs)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [load, pollMs])

  const refresh = useCallback(async () => {
    await load()
  }, [load])

  return { status, error, loading, refresh }
}
