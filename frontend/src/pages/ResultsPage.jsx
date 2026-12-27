import { useState } from 'react'
import Disclaimer from '../components/Disclaimer.jsx'
import ReportHistory from '../components/ReportHistory.jsx'
import SummaryCard from '../components/SummaryCard.jsx'
import TestCard from '../components/TestCard.jsx'
import { useLocale } from '../context/LocaleContext.jsx'
import { useRequest } from '../hooks/useRequest.js'
import { formatNumber } from '../utils/numbers.js'
import { deleteReport, getReport } from '../services/api.js'

const PrintIcon = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M6 9V3h12v6" />
    <path d="M6 18H4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2" />
    <rect x="6" y="14" width="12" height="7" rx="1" />
  </svg>
)

const CopyIcon = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <rect x="9" y="9" width="12" height="12" rx="2" />
    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
  </svg>
)

const TrashIcon = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2" />
    <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
  </svg>
)

export default function ResultsPage({ reportId, onReset }) {
  const { t } = useLocale()
  const [deleted, setDeleted] = useState(false)
  const [copied, setCopied] = useState(false)

  const { data, error, loading } = useRequest(() => getReport(reportId), [reportId])

  async function handleDelete() {
    try { await deleteReport(reportId) } catch { /* best-effort */ }
    setDeleted(true)
  }

  function handlePrint() {
    window.print()
  }

  function handleCopy() {
    if (!data) return
    const bullets = data.summary?.bullets ?? []
    const text = [data.summary?.headline, ...bullets, data.summary?.important_note]
      .filter(Boolean)
      .join('\n')
    if (!navigator.clipboard) return
    navigator.clipboard.writeText(text).then(
      () => {
        setCopied(true)
        setTimeout(() => setCopied(false), 1800)
      },
      () => {},
    )
  }

  if (error) {
    return (
      <main className="shell" id="main-content" tabIndex={-1}>
        <div className="empty-state" style={{ paddingTop: 'var(--space-16)' }}>
          <h2>Unable to load results</h2>
          <p className="error-text" style={{ marginTop: 'var(--space-3)' }}>
            {error.message}
          </p>
          <div className="btn-row" style={{ justifyContent: 'center' }}>
            <button type="button" className="btn btn--primary" onClick={onReset}>
              {t('new_report')}
            </button>
          </div>
        </div>
      </main>
    )
  }

  if (deleted) {
    return (
      <main className="shell" id="main-content" tabIndex={-1}>
        <div className="empty-state" style={{ paddingTop: 'var(--space-16)' }}>
          <h2>Report deleted</h2>
          <p className="muted" style={{ marginTop: 'var(--space-3)' }}>
            Your uploaded file and results have been removed from the server.
          </p>
          <div className="btn-row" style={{ justifyContent: 'center' }}>
            <button type="button" className="btn btn--primary" onClick={onReset}>
              {t('new_report')}
            </button>
          </div>
        </div>
      </main>
    )
  }

  if (!data) {
    return (
      <main className="shell" id="main-content" tabIndex={-1}>
        <div className="progress" style={{ marginTop: 'var(--space-12)' }}>
          <div className="progress-track">
            <div className="progress-fill progress-fill--indeterminate" />
          </div>
          <div className="progress-meta">
            <span>{t('loading')}</span>
          </div>
        </div>
      </main>
    )
  }
  const groups = data.groups ?? {}
  const explanationsByName = new Map(
    (data.explanations ?? []).map((item) => [item.test_name, item]),
  )
  const counts = data.counts ?? {}
  const total = Math.max(counts.total ?? 0, 1)
  const outside = (counts.low ?? 0) + (counts.high ?? 0) + (counts.abnormal ?? 0)
  const segments = [
    { key: 'normal', label: 'Normal', value: counts.normal ?? 0 },
    { key: 'outside', label: 'Outside range', value: outside },
    { key: 'unknown', label: 'Unable to determine', value: counts.unknown ?? 0 },
  ]

  return (
    <main className="shell" id="main-content" tabIndex={-1}>
      <header className="hero" style={{ paddingBottom: 'var(--space-4)' }}>
        <h1>{t('results_title')}</h1>
        <p className="hero-tagline" style={{ fontSize: 'var(--fs-14)' }}>
          {data.filename} ·{' '}
          {data.meta?.ocr_used ? 'Read using OCR' : 'Read from text'} ·{' '}
          {data.meta?.page_count} page(s)
        </p>
      </header>

      {data.meta?.readers?.length ? (
        <section className="reader-status" aria-label="How your report was read">
          <div>
            <strong>{data.meta.readers.includes('rapidocr') ? 'Local document vision' : 'Report text extraction'}</strong>
            <p>{data.meta.readers.includes('rapidocr')
              ? 'Image reading runs on this server. Report images are not sent to the language model.'
              : 'Selectable PDF text is used directly to avoid unnecessary image recognition.'}</p>
          </div>
          <div>
            <strong>{data.meta.nlp_status === 'completed' ? 'NLP source check completed'
              : data.meta.nlp_status === 'partial' ? 'NLP source check partially completed'
              : 'Local extraction available'}</strong>
            <p>{data.meta.review_required > 0
              ? `${data.meta.review_required} reading(s) need review. Uncertain readings are not classified as normal, high or low.`
              : 'Range comparisons use Python, not the language model. Always compare readings with your report.'}</p>
          </div>
        </section>
      ) : null}

      <section className="verdict" aria-label="Results overview">
        <div className="verdict-strip" role="img" aria-label={segments.map((seg) => `${seg.label}: ${seg.value}`).join(', ')}>
          {segments.map((seg) =>
            seg.value > 0 ? (
              <span
                key={seg.key}
                className={`verdict-seg verdict-seg--${seg.key}`}
                style={{ width: `${(seg.value / total) * 100}%` }}
              />
            ) : null,
          )}
        </div>
        <div className="verdict-legend">
          {segments.map((seg) => (
            <span className="verdict-key" key={seg.key}>
              <span
                className="verdict-dot"
                style={{ background: `var(--${seg.key === 'normal' ? 'ok' : seg.key === 'outside' ? 'warn' : 'unknown'})` }}
                aria-hidden="true"
              />
              {seg.label}
              <span className="verdict-count">{formatNumber(seg.value)}</span>
            </span>
          ))}
        </div>
      </section>

      <SummaryCard summary={data.summary} counts={data.counts} />

      {data.ai_error ? (
        <p className="notice">
          AI explanations are unavailable ({data.ai_error}). The results below
          are shown directly from your report.
        </p>
      ) : null}

      {data.ai_notice ? (
        <p className="notice" role="status">
          {data.ai_notice}
        </p>
      ) : null}

      {data.meta?.warnings?.length ? (
        <div className="warning-list" role="status">
          {data.meta.warnings.map((warning, index) => (
            <p className="warning-item" key={index}>
              {warning}
            </p>
          ))}
        </div>
      ) : null}

      {data.validation?.contradictions?.length ? (
        <p className="notice">
          {data.validation.repaired && data.explanations?.length
            ? 'An inconsistent AI explanation was regenerated using the verified facts.'
            : 'Inconsistent AI explanations were omitted. The verified results below are unchanged.'}
        </p>
      ) : null}

      {Object.entries(groups).map(([groupName, items]) =>
        items.length ? (
          <section key={groupName} className="group">
            <h2 className="group-title">
              {groupName}
              <span className="group-count">{formatNumber(items.length)}</span>
            </h2>
            {items.map((item, index) => (
              <TestCard
                key={`${item.test_name}-${item.source_page}-${index}`}
                result={item}
                explanation={explanationsByName.get(item.test_name)}
              />
            ))}
          </section>
        ) : null,
      )}

      {!data.results?.length ? (
        <div className="empty-state">
          <h2>No test results found</h2>
          <p className="muted" style={{ marginTop: 'var(--space-2)' }}>
            We could not identify test results in this report. Try the original
            PDF or a clearer, well-lit image of the full page.
          </p>
        </div>
      ) : null}

      {data.results?.length ? (
        <ReportHistory reportId={reportId} results={data.results} />
      ) : null}

      <Disclaimer />

      <div className="btn-row">
        <button type="button" className="btn btn--primary" onClick={onReset}>
          {t('new_report')}
        </button>
        <button type="button" className="btn btn--secondary" onClick={handlePrint}>
          <PrintIcon />
          {t('print_pdf')}
        </button>
        <button type="button" className="btn btn--secondary" onClick={handleCopy}>
          <CopyIcon />
          {copied ? 'Copied ✓' : t('copy_summary')}
        </button>
        <button type="button" className="btn btn--danger" onClick={handleDelete}>
          <TrashIcon />
          {t('delete')}
        </button>
      </div>
    </main>
  )
}
