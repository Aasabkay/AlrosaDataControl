import { useState } from 'react'

import { api } from '../api'
import { Loading, ErrorNote, Panel } from '../components/ui'
import { useApi } from '../hooks/useApi'

const LABELS = {
  inventory_number: 'Инвентарный номер',
  serial_number: 'Серийный номер',
  ip_address: 'IP-адрес',
}

function ruleLabel(key) {
  return LABELS[key] ? `${LABELS[key]} (${key})` : key
}

function FormatsForm({ initial }) {
  const [values, setValues] = useState(initial)
  const [saved, setSaved] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  function setPattern(key, value) {
    setValues({ ...values, [key]: value })
    setSaved(null)
    setError(null)
  }

  async function save() {
    setBusy(true)
    setError(null)
    setSaved(null)
    try {
      const result = await api.put('/rules/formats', { formats: values })
      setValues(result.formats)
      setSaved('Правила сохранены')
    } catch (saveFailure) {
      setError(saveFailure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="rules-form">
        {Object.entries(values).map(([key, pattern]) => (
          <label key={key}>
            {ruleLabel(key)}
            <input
              type="text"
              value={pattern}
              spellCheck={false}
              onChange={(event) => setPattern(key, event.target.value)}
            />
          </label>
        ))}
      </div>
      <div className="controls">
        <button className="button-like" type="button" disabled={busy} onClick={save}>
          Сохранить правила
        </button>
        <button className="button-like secondary" type="button" disabled={busy}
                onClick={() => { setValues(initial); setSaved(null); setError(null) }}>
          Вернуть исходные
        </button>
        {saved && <span className="muted">{saved}</span>}
      </div>
      {error && <ErrorNote message={error} />}
    </>
  )
}

export default function Rules() {
  const { data, loading, error } = useApi('/rules/formats')

  if (loading) return <Loading />
  if (error) return <ErrorNote message={error} />

  return (
    <Panel title="Правила форматов полей">
      <p className="muted">
        Регулярные выражения проверяют значения полей при импорте инвентарной таблицы.
        Шаблоны хранятся в базе данных.
      </p>
      <FormatsForm initial={data.formats} />
    </Panel>
  )
}
