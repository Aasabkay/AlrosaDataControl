import { useState } from 'react'

import { api } from '../api'
import { Loading, ErrorNote, Panel } from '../components/ui'
import { useApi } from '../hooks/useApi'
import { useLatestRun } from '../hooks/useLatestRun'


function splitCommission(value) {
  return value
    .split(/[;,]/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function buildQuery(format, meta) {
  const params = new URLSearchParams({ format })
  for (const field of ['organization', 'responsible', 'period_start', 'period_end']) {
    const value = (meta[field] ?? '').trim()
    if (value) params.append(field, value)
  }
  for (const member of meta.commission) params.append('commission', member)
  return params.toString()
}

export default function Report() {
  const { runId } = useLatestRun()
  const { data: report, loading, error } = useApi(
    runId ? `/reconciliations/${runId}/summary` : null
  )
  const [downloadError, setDownloadError] = useState(null)
  const [overrides, setOverrides] = useState(null)

  if (loading) return <Loading />
  if (error) return <ErrorNote message={error} />
  if (!report) return <p className="muted">Сверок ещё не было.</p>

  const summary = report.summary
  const defaults = {
    organization: report.meta.organization ?? '',
    responsible: report.meta.responsible ?? '',
    period_start: report.meta.period_start ?? '',
    period_end: report.meta.period_end ?? '',
    commission: (report.meta.commission ?? []).join(', '),
  }
  const form = overrides ?? defaults

  function setField(field, value) {
    setOverrides({ ...form, [field]: value })
  }

  async function download(format, filename) {
    setDownloadError(null)
    const meta = {
      organization: form.organization,
      responsible: form.responsible,
      period_start: form.period_start,
      period_end: form.period_end,
      commission: splitCommission(form.commission),
    }
    try {
      await api.download(
        `/reconciliations/${runId}/report?${buildQuery(format, meta)}`,
        filename,
      )
    } catch (downloadFailure) {
      setDownloadError(downloadFailure.message)
    }
  }

  return (
    <>
      <Panel title="Реквизиты акта">
        <div className="meta-form">
          <label>
            Организация
            <input
              type="text"
              value={form.organization}
              onChange={(event) => setField('organization', event.target.value)}
            />
          </label>
          <label>
            Ответственный
            <input
              type="text"
              value={form.responsible}
              onChange={(event) => setField('responsible', event.target.value)}
            />
          </label>
          <label>
            Период с (ДД.ММ.ГГГГ)
            <input
              type="text"
              value={form.period_start}
              placeholder="01.01.2026"
              onChange={(event) => setField('period_start', event.target.value)}
            />
          </label>
          <label>
            Период по (ДД.ММ.ГГГГ)
            <input
              type="text"
              value={form.period_end}
              placeholder="31.12.2026"
              onChange={(event) => setField('period_end', event.target.value)}
            />
          </label>
          <label className="wide">
            Комиссия (через запятую)
            <input
              type="text"
              value={form.commission}
              placeholder="Иванов И.И., Петров П.П."
              onChange={(event) => setField('commission', event.target.value)}
            />
          </label>
        </div>
        <div className="controls">
          <button
            className="button-like"
            type="button"
            onClick={() => download('xlsx', `report_${runId}.xlsx`)}
          >
            Скачать XLSX с реквизитами
          </button>
          <button
            className="button-like secondary"
            type="button"
            onClick={() => download('json', `report_${runId}.json`)}
          >
            JSON
          </button>
          <button
            className="link"
            type="button"
            onClick={() => setOverrides(null)}
          >
            Сбросить к значениям по умолчанию
          </button>
        </div>
        {downloadError && <ErrorNote message={downloadError} />}
      </Panel>

      <Panel title="Отчёт о сверке">
        <dl className="kv">
          <div className="kv-row">
            <dt>Организация</dt>
            <dd>{report.meta.organization || '—'}</dd>
          </div>
          <div className="kv-row">
            <dt>Ответственный</dt>
            <dd>{report.meta.responsible || '—'}</dd>
          </div>
          <div className="kv-row">
            <dt>Дата составления</dt>
            <dd>{report.meta.generated_at}</dd>
          </div>
          <div className="kv-row">
            <dt>Период инвентаризации</dt>
            <dd>
              {report.meta.period_start ?? '—'} — {report.meta.period_end ?? '—'}
            </dd>
          </div>
          <div className="kv-row">
            <dt>Комиссия</dt>
            <dd>{report.meta.commission.join(', ') || '—'}</dd>
          </div>
        </dl>

        <h3 className="sub-title">Классификация ошибок</h3>
        <table className="data">
          <thead>
            <tr>
              <th>Показатель</th>
              <th>Значение</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>Всего активов</td><td>{summary.assets_total}</td></tr>
            <tr><td>Активов с замечаниями</td><td>{summary.assets_with_issues}</td></tr>
            <tr><td>Неоднозначное сопоставление</td><td>{summary.ambiguous_assets}</td></tr>
            <tr><td>Всего ошибок</td><td>{summary.issues_total}</td></tr>
            <tr><td>Исключено строк</td><td>{summary.excluded_rows}</td></tr>
            <tr><td>Дубликаты</td><td>{summary.duplicates}</td></tr>
            <tr><td>Пропуски и статусы</td><td>{summary.missing_or_status}</td></tr>
            <tr><td>Расхождения</td><td>{summary.mismatches}</td></tr>
          </tbody>
        </table>

        <h3 className="sub-title">Выводы</h3>
        <ul className="plain-list">
          {report.recommendations.map((item, index) => (
            <li key={index}>{item}</li>
          ))}
        </ul>
      </Panel>
    </>
  )
}
