import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DataMigrationPage from '../../../backend/app/modules/migration_import/frontend/components/settings/DataMigrationPage.vue'

// The catalog mapping review fetched one page of proposals (page_size=200,
// the endpoint's cap) and had no pager, so rows 201+ of a large legacy
// catalog could not be reviewed (#1458).

const TOTAL = 260

interface Row { id: string, canonical_uuid: string, source_label: string, operator_action: string }

const { get, post, patch, store } = vi.hoisted(() => {
  const store: { rows: Row[] } = { rows: [] }
  return {
    store,
    get: vi.fn(async (url: string) => {
      const u = new URL(url, 'http://x')
      if (u.pathname.endsWith('/proposals')) {
        const page = Number(u.searchParams.get('page') ?? 1)
        const size = Math.min(Number(u.searchParams.get('page_size') ?? 50), 200)
        // Same order as ProposalsService.list_proposals: operator_action, then label.
        const sorted = [...store.rows].sort((x, y) =>
          x.operator_action.localeCompare(y.operator_action) || x.source_label.localeCompare(y.source_label))
        const data = sorted.slice((page - 1) * size, page * size).map(r => ({
          ...r,
          source_code: null,
          source_tipo_odg: null,
          proposed_action: 'create',
          proposed_target_id: null,
          proposed_target_label: null,
          proposed_target_category_key: null,
          proposed_score: null
        }))
        return { data, total: store.rows.length, page, page_size: size }
      }
      return { data: {} }
    }),
    post: vi.fn(async (url: string) => {
      if (url.endsWith('/upload') || url.endsWith('/jobs')) {
        return { data: { id: 'job-1', status: 'uploaded', error: null, original_filename: 'x.dpm', file_size: 1, source_system: null, format_version: null, tenant_label: null, total_entities: 0, processed_entities: 0 } }
      }
      if (url.endsWith('/validate')) {
        return { data: { id: 'job-1', status: 'validated', error: null, original_filename: 'x.dpm', file_size: 1, source_system: null, format_version: null, tenant_label: null, total_entities: 0, processed_entities: 0 } }
      }
      if (url.endsWith('/preview')) {
        return { data: {
          job: { id: 'job-1', status: 'validated', error: null, original_filename: 'x.dpm', file_size: 1, source_system: null, format_version: null, tenant_label: null, total_entities: 0, processed_entities: 0 },
          entities: [], warnings: [], files: { total: 0, with_sha256: 0, without_sha256: 0 },
          verifactu_data_detected: false, verifactu_module_installed: false
        } }
      }
      if (url.endsWith('/proposals')) {
        return { data: { total: store.rows.length, link: 0, fuzzy_link: 0, create: store.rows.length } }
      }
      return { data: {} }
    }),
    patch: vi.fn(async (url: string, body: { operator_action: string }) => {
      const uuid = url.split('/').pop()
      const row = store.rows.find(r => r.canonical_uuid === uuid)!
      row.operator_action = body.operator_action
      return { data: row }
    })
  }
})

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('useApi', () => () => ({ get, post, patch, put: vi.fn(), del: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

beforeEach(() => {
  get.mockClear()
  post.mockClear()
  patch.mockClear()
  store.rows = Array.from({ length: TOTAL }, (_, i) => ({
    id: `id-${i}`,
    canonical_uuid: `uuid-${i}`,
    source_label: `Treatment ${String(i).padStart(3, '0')}`,
    operator_action: 'pending'
  }))
})

async function openReview() {
  const w = await mountSuspended(DataMigrationPage)
  const input = w.find('input[type="file"]')
  Object.defineProperty(input.element, 'files', { value: [new File(['x'], 'x.dpm')] })
  await input.trigger('change')
  await w.findAll('button').find(b => b.text() === 'migrationImport.upload.submit')!.trigger('click')
  await flushPromises()
  await w.findAll('button').find(b => b.text() === 'migrationImport.proposals.build')!.trigger('click')
  await flushPromises()
  return w
}

const labels = (w: Awaited<ReturnType<typeof openReview>>) =>
  w.findAll('tbody tr').map(tr => tr.find('.font-medium').text())

async function clickPage(w: Awaited<ReturnType<typeof openReview>>, n: number) {
  const btn = w.findAll('button').find(b => b.text() === String(n))
  expect(btn, `page ${n} button`).toBeDefined()
  await btn!.trigger('click')
  await flushPromises()
}

describe('migration proposals review pager (#1458)', () => {
  it('reaches every proposal, including the ones past the first 200', async () => {
    const w = await openReview()
    const pageSize = labels(w).length
    expect(pageSize).toBeGreaterThan(0)
    expect(pageSize).toBeLessThan(TOTAL)

    const lastPage = Math.ceil(TOTAL / pageSize)
    await clickPage(w, lastPage)
    expect(labels(w)).toContain(`Treatment ${TOTAL - 1}`)
  })

  it('keeps a decision made on a later page after going to another and back', async () => {
    const w = await openReview()
    const lastPage = Math.ceil(TOTAL / labels(w).length)
    await clickPage(w, lastPage)
    const row = w.findAll('tbody tr').find(tr => tr.text().includes(`Treatment ${TOTAL - 1}`))!
    await row.findAll('button').find(b => b.text() === 'migrationImport.proposals.ignoreRow')!.trigger('click')
    await flushPromises()
    expect(patch).toHaveBeenCalledWith(
      `/api/v1/migration_import/jobs/job-1/proposals/uuid-${TOTAL - 1}`,
      { operator_action: 'ignored' }
    )

    await clickPage(w, 2)
    await clickPage(w, 1)
    // Decided rows sort before pending ones, so it now leads page 1.
    const first = w.find('tbody tr')
    expect(first.text()).toContain(`Treatment ${TOTAL - 1}`)
    expect(first.text()).toContain('migrationImport.proposals.operatorIgnored')
  })

  it('stays on the current page after a row decision', async () => {
    const w = await openReview()
    await clickPage(w, 2)
    get.mockClear()
    await w.find('tbody tr').findAll('button').find(b => b.text() === 'migrationImport.proposals.acceptRow')!.trigger('click')
    await flushPromises()
    const reloaded = get.mock.calls.map(([url]) => String(url)).filter(u => u.includes('/proposals?'))
    expect(reloaded).toHaveLength(1)
    expect(reloaded[0]).toContain('page=2&')
  })

  it('bulk accept goes to the job-wide endpoint, not per loaded row', async () => {
    const w = await openReview()
    await w.findAll('button').find(b => b.text() === 'migrationImport.proposals.bulkAccept')!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      '/api/v1/migration_import/jobs/job-1/proposals/bulk_accept',
      { min_score: 0.9, include_exact: true }
    )
    expect(patch).not.toHaveBeenCalled()
  })
})
