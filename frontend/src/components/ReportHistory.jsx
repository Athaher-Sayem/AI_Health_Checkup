import { useState } from 'react'
import { compare, deleteReports, loadReports, saveReport } from '../utils/history.js'

const STATUS_LABEL = { normal: 'Normal', low: 'Low', high: 'High' }

function today() {
  const now = new Date()
  const pad = (value) => String(value).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

function formatDate(date) {
  return new Date(`${date}T00:00`).toLocaleDateString('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric',
  })
}

function ValueCell({ result }) {
  return (
    <td>
      {[result.value_text, result.unit].filter(Boolean).join(' ')}
      <span className="history-status">{STATUS_LABEL[result.status] ?? 'Not classified'}</span>
    </td>
  )
}

/** Compare this report with earlier ones the person saved in this browser. */
export default function ReportHistory({ reportId, results }) {
  const [reports, setReports] = useState(() => loadReports())
  const saved = reports.find((item) => item.id === reportId)
  const [date, setDate] = useState(saved?.date ?? today())
  const [error, setError] = useState('')

  const changes = date ? compare({ id: reportId, date, results }, reports) : []

  function handleSave(event) {
    event.preventDefault()
    try {
      setReports(saveReport({ id: reportId, date, results }))
      setError('')
    } catch {
      setError('This browser did not allow saving.')
    }
  }

  function handleDelete() {
    if (!window.confirm('Delete all saved values from this browser?')) return
    deleteReports()
    setReports([])
  }

  return (
    <section className="group history" aria-labelledby="history-title">
      <h2 className="group-title" id="history-title">Compare over time</h2>
      <p className="muted">
        Save these values to compare them with your next report. They stay in this
        browser, so do not save them on a shared computer.
      </p>

      <form className="history-form" onSubmit={handleSave}>
        <label htmlFor="report-date">Date on the report</label>
        <input
          id="report-date"
          type="date"
          required
          max={today()}
          value={date}
          onChange={(event) => setDate(event.target.value)}
        />
        <button type="submit" className="btn btn--secondary">
          {saved ? 'Update date' : 'Save values'}
        </button>
        {reports.length ? (
          <button type="button" className="btn btn--danger" onClick={handleDelete}>
            Delete saved values
          </button>
        ) : null}
      </form>
      <p role="status" className={error ? 'error-text' : 'muted'}>
        {error || (saved ? `Saved for ${formatDate(saved.date)}.` : '')}
      </p>

      {changes.map((result) => (
        <article className="test-card" key={result.test_name}>
          <h3 className="test-name">{result.test_name}</h3>
          <table className="history-table">
            <thead>
              <tr><th scope="col">Date</th><th scope="col">Value</th></tr>
            </thead>
            <tbody>
              {result.earlier.map((item) => (
                <tr key={item.date + item.value}>
                  <th scope="row">{formatDate(item.date)}</th>
                  <ValueCell result={item} />
                </tr>
              ))}
              <tr>
                <th scope="row">{formatDate(date)} (this report)</th>
                <ValueCell result={result} />
              </tr>
            </tbody>
          </table>
        </article>
      ))}

      {changes.length ? (
        <p className="muted">
          A change is not always better or worse. Laboratories can use different
          methods and ranges, so ask your doctor what it means.
        </p>
      ) : reports.some((item) => item.id !== reportId) ? (
        <p className="muted">
          No earlier saved report has the same test in the same unit.
        </p>
      ) : null}
    </section>
  )
}
