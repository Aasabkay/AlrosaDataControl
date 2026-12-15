import { useCallback, useEffect, useState } from 'react'

import { api } from '../api'

const ACTIVE_STATUSES = new Set(['pending', 'running'])
const POLL_INTERVAL_MS = 1500

export function useLatestRun() {
  const [runs, setRuns] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    let alive = true
    let timer = null

    api
      .get('/reconciliations/')
      .then((data) => {
        if (!alive) return
        setRuns(data)
        setError(null)
        setLoading(false)
        const newest = Array.isArray(data) && data.length > 0 ? data[0] : null
        if (newest && ACTIVE_STATUSES.has(newest.status)) {
          timer = setTimeout(() => setTick((value) => value + 1), POLL_INTERVAL_MS)
        }
      })
      .catch((loadError) => {
        if (!alive) return
        setError(loadError.message)
        setLoading(false)
      })

    return () => {
      alive = false
      if (timer) clearTimeout(timer)
    }
  }, [tick])

  const reload = useCallback(() => setTick((value) => value + 1), [])
  const latest = Array.isArray(runs) && runs.length > 0 ? runs[0] : null
  const doneRun = Array.isArray(runs) ? runs.find((run) => run.status === 'done') : null

  return {
    runId: doneRun ? doneRun.run_id : null,
    latest,
    running: Boolean(latest && ACTIVE_STATUSES.has(latest.status)),
    loading,
    error,
    reload,
  }
}
