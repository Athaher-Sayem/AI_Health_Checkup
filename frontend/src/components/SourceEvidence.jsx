/** Source previews stay in the expiring report response, never browser storage. */
export default function SourceEvidence({ result }) {
  const score = Number(result.source_confidence)
  const hasScore = result.source_confidence != null && Number.isFinite(score)
  const hasImage = typeof result.source_image === 'string'
    && result.source_image.startsWith('data:image/png;base64,')

  return (
    <div className="source-evidence">
      {result.needs_review ? (
        <div className="review-warning" role="note">
          <strong>Needs review</strong>
          {(result.review_reasons?.length ? result.review_reasons : [
            'Check this reading against the original report before using it.',
          ]).map((reason, index) => <p key={index}>{reason}</p>)}
        </div>
      ) : null}
      {result.nlp_checked ? <p className="source-check">NLP checked against source</p> : null}
      {hasImage ? (
        <details className="source-preview">
          <summary>Compare with source image</summary>
          <img
            src={result.source_image}
            alt={`Source row for ${result.test_name}, page ${result.source_page}`}
            loading="lazy"
          />
          {hasScore ? <p>Recognition score: {Math.round(score * 100)}%</p> : null}
          <p className="source-score-note">A recognition score is not a guarantee of accuracy. Check every digit and unit.</p>
        </details>
      ) : hasScore ? (
        <p className="source-score-note">Recognition score: {Math.round(score * 100)}%. Compare this reading with your original report.</p>
      ) : null}
    </div>
  )
}
