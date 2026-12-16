import { useCallback, useEffect, useRef, useState } from 'react'

import { api } from '../api'


export function usePaged(path, pageSize = 200) {
  const [items, setItems] = useState([])
  const [total, setTotal] = useState(null)
  const [loading, setLoading] = useState(Boolean(path))
  const [error, setError] = useState(null)
  const requestId = useRef(0)
  const loadingRef = useRef(false)

  const fetchPage = useCallback(
    async (offset, append) => {
      if (!path) {
        requestId.current += 1
        loadingRef.current = false
        setItems([])
        setTotal(null)
        setLoading(false)
        return
      }

      const separator = path.includes('?') ? '&' : '?'
      const current = ++requestId.current
      loadingRef.current = true
      setLoading(true)
      setError(null)

      try {
        const page = await api.get(`${path}${separator}limit=${pageSize}&offset=${offset}`)
        if (current !== requestId.current) return
        const chunk = Array.isArray(page) ? page : page.items
        const totalCount = Array.isArray(page) ? page.length : page.total
        setItems((previous) => (append ? [...previous, ...chunk] : chunk))
        setTotal(totalCount)
      } catch (loadError) {
        if (current !== requestId.current) return
        setError(loadError.message)
      } finally {
        if (current === requestId.current) {
          loadingRef.current = false
          setLoading(false)
        }
      }
    },
    [path, pageSize],
  )

  useEffect(() => {
    setItems([])
    setTotal(null)
    fetchPage(0, false)
  }, [fetchPage])

  const loadMore = () => {
    if (loadingRef.current) return
    fetchPage(items.length, true)
  }
  const hasMore = total !== null && items.length < total

  return { items, total, loading, error, loadMore, hasMore }
}
