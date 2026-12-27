import assert from 'node:assert/strict'
import test from 'node:test'
import { compare, deleteReports, loadReports, saveReport } from '../src/utils/history.js'

function fakeStorage(items = {}) {
  return {
    getItem: (key) => items[key] ?? null,
    setItem: (key, value) => { items[key] = value },
    removeItem: (key) => { delete items[key] },
  }
}

const row = (test_name, value, unit = 'g/dL', more = {}) => ({
  test_name, value, value_text: String(value), unit, status: 'normal', ...more,
})

test('compares the same test and unit, oldest first', () => {
  const storage = fakeStorage()
  saveReport({ id: 'b', date: '2026-06-01', results: [row('Hemoglobin', 11)] }, storage)
  saveReport({ id: 'a', date: '2026-01-01', results: [row('HEMOGLOBIN ', 10)] }, storage)
  const now = { id: 'c', date: '2026-12-01', results: [row('Hemoglobin', 12), row('Sodium', 140)] }
  const found = compare(now, loadReports(storage))
  assert.equal(found.length, 1)
  assert.deepEqual(found[0].earlier.map((item) => item.value), [10, 11])
})

test('leaves out values that could mislead', () => {
  const storage = fakeStorage()
  saveReport({
    id: 'a',
    date: '2026-01-01',
    results: [
      row('Glucose', 5.5, 'mmol/L'),
      row('Iron', 9, 'g/dL', { needs_review: true }),
      row('Protein', 1), row('Protein', 2),
    ],
  }, storage)
  saveReport({ id: 'b', date: '2026-02-01', results: [row('Urea', 5)] }, storage)
  saveReport({ id: 'later', date: '2027-01-01', results: [row('Calcium', 9)] }, storage)
  const now = {
    id: 'c',
    date: '2026-12-01',
    results: [row('Glucose', 99, 'mg/dL'), row('Iron', 8), row('Protein', 3), row('Calcium', 8),
      row('Urea', 6), row('Urea', 7)],
  }
  assert.deepEqual(compare(now, loadReports(storage)), [])
})

test('saving again corrects the date, and only values are stored', () => {
  const storage = fakeStorage()
  const results = [row('Hemoglobin', 11, 'g/dL', { raw_line: 'private text', source_image: 'x' })]
  saveReport({ id: 'a', date: '2026-01-01', results }, storage)
  const reports = saveReport({ id: 'a', date: '2026-02-01', results }, storage)
  assert.equal(reports.length, 1)
  assert.equal(reports[0].date, '2026-02-01')
  assert.ok(!JSON.stringify(reports).includes('private'))
  deleteReports(storage)
  assert.deepEqual(loadReports(storage), [])
})

test('broken storage is treated as empty', () => {
  assert.deepEqual(loadReports(fakeStorage({ 'saved-reports': '{oops' })), [])
})
