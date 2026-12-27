/**
 * Values the person chose to keep, stored only in this browser.
 * The server still forgets every report.
 */
const KEY = 'saved-reports'

export const normalize = (text) =>
  (text ?? '').toLowerCase().replace(/[\s.,()-]+/g, ' ').trim()

/** Units keep their exact case: "mg" and "Mg" are not the same. */
const sameUnit = (a, b) => (a ?? '').replace(/\s/g, '') === (b ?? '').replace(/\s/g, '')

const isComparable = (result) =>
  typeof result.value === 'number' && !result.needs_review && !result.qualitative

export function loadReports(storage = localStorage) {
  try {
    const saved = JSON.parse(storage.getItem(KEY))
    return Array.isArray(saved) ? saved : []
  } catch {
    return []
  }
}

/** Saving the same report again replaces it, for example to correct its date. */
export function saveReport({ id, date, results }, storage = localStorage) {
  const report = {
    id,
    date,
    results: results
      .filter(isComparable)
      .map(({ test_name, value, value_text, unit, status }) => ({
        test_name, value, value_text, unit, status,
      })),
  }
  const others = loadReports(storage).filter((item) => item.id !== id)
  const reports = [...others, report].sort((a, b) => a.date.localeCompare(b.date))
  storage.setItem(KEY, JSON.stringify(reports))
  return reports
}

export function deleteReports(storage = localStorage) {
  storage.removeItem(KEY)
}

/**
 * Earlier values of the tests in this report, oldest first.
 * A value counts only when the test name and unit are the same, because
 * laboratories use different units and converting them could mislead.
 */
export function compare(report, reports) {
  const comparable = report.results.filter(isComparable)
  return comparable.flatMap((result) => {
    const same = (item) =>
      normalize(item.test_name) === normalize(result.test_name) &&
      sameUnit(item.unit, result.unit)
    // Two rows with the same name cannot be told apart, so neither is used.
    if (comparable.filter(same).length > 1) return []
    const earlier = reports.flatMap((saved) => {
      if (saved.id === report.id || saved.date >= report.date) return []
      const match = saved.results.filter(same)
      return match.length === 1 ? [{ ...match[0], date: saved.date }] : []
    })
    return earlier.length ? [{ ...result, earlier }] : []
  })
}
