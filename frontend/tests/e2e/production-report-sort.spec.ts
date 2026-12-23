import { test, expect } from './_fixtures'

const path = '/reports/payments/production-by-professional'
const endpoint = '/api/v1' + path

test('production sorting is applied to the report, URL, CSV and print', async ({ loggedIn }) => {
  await loggedIn.goto(`${path}?from=2026-01-01&to=2026-01-31`)
  const sortBy = loggedIn.getByRole('combobox', { name: 'Sort by' })
  const exportCsv = loggedIn.getByRole('button', { name: 'Export CSV' })
  await expect(exportCsv).toBeVisible({ timeout: 20000 })

  await sortBy.click()
  await loggedIn.getByRole('option', { name: 'Patient', exact: true }).click()
  await loggedIn.getByRole('button', { name: 'Ascending' }).click()
  const patientRequest = loggedIn.waitForRequest((request) => {
    const url = new URL(request.url())
    return url.pathname === endpoint && url.searchParams.get('sort') === 'patient'
  })
  await loggedIn.getByRole('button', { name: 'Run report' }).click()
  expect(new URL((await patientRequest).url()).searchParams.get('order')).toBe('desc')
  await expect(loggedIn).toHaveURL(/[?&]sort=patient&order=desc/)

  await loggedIn.reload()
  await expect(sortBy).toContainText('Patient')
  await expect(loggedIn.getByRole('button', { name: 'Descending' })).toBeVisible()
  await expect(exportCsv).toBeVisible()

  // Draft changes take effect on Run report. Export and print follow
  // the rows currently on screen until then.
  await sortBy.click()
  await loggedIn.getByRole('option', { name: 'Amount', exact: true }).click()
  const csvRequest = loggedIn.waitForRequest((request) => {
    const url = new URL(request.url())
    return url.pathname === endpoint && url.searchParams.get('format') === 'csv'
  })
  await exportCsv.click()
  const csvQuery = new URL((await csvRequest).url()).searchParams
  expect(csvQuery.get('sort')).toBe('patient')
  expect(csvQuery.get('order')).toBe('desc')

  const printLabel = loggedIn.getByText('Sorted by: Patient (Descending)')
  await expect(printLabel).not.toBeVisible()
  await loggedIn.emulateMedia({ media: 'print' })
  await expect(printLabel).toBeVisible()
})

test.describe('production permissions', () => {
  test.use({ role: 'dentist' })

  test('hides the report action and denies direct navigation', async ({ loggedIn }) => {
    await loggedIn.goto('/reports/payments')
    await expect(loggedIn.getByRole('heading', { name: 'Payment reports' })).toBeVisible()
    await expect(loggedIn.getByRole('link', { name: 'Production by professional' })).toHaveCount(0)

    await loggedIn.goto(path)
    await expect(loggedIn.getByText('Access denied', { exact: true })).toBeVisible()
    await expect(loggedIn.getByRole('button', { name: 'Run report' })).toHaveCount(0)
    await expect(loggedIn.getByRole('button', { name: 'Export CSV' })).toHaveCount(0)
  })
})
