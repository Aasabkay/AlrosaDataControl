import { useCallback, useEffect, useState } from 'react'

import { api } from '../api'


export function usePaged(path, pageSize = 200) {
  const [items, setItems] = useState([])
  const [total, setTotal] = useState(null)
  const [loading, setLoading] = useState(Boolean(path))
  const [error, setError] = useState(null)

  const fetchPage = useCallback(
    async (offset, append) => {
      if (!path) {
        setItems([])
        setTotal(null)
        setLoading(false)
        return
      }

      const separator = path.includes('?') ? '&' : '?'
      setLoading(true)
      setError(null)

      try {
        const page = await api.get(`${path}${separator}limit=${pageSize}&offset=${offset}`)
        const chunk = Array.isArray(page) ? page : page.items
        const totalCount = Array.isArray(page) ? page.length : page.total
        setItems((previous) => (append ? [...previous, ...chunk] : chunk))
        setTotal(totalCount)
      } catch (loadError) {
        setError(loadError.message)
      } finally {
        setLoading(false)
      }
    },
    [path, pageSize],
  )

  useEffect(() => {
    setItems([])
    setTotal(null)
    fetchPage(0, false)
  }, [fetchPage])

  const loadMore = () => fetchPage(items.length, true)
  const hasMore = total !== null && items.length < total

  return { items, total, loading, error, loadMore, hasMore }
}
