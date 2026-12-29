import { describe, expect, it } from 'vitest'
import { clearPendingCounters, listPendingCounters } from '~/composables/usePendingRegistry'
import { PERMISSIONS } from '~/config/permissions'
import { treatmentPlanPendingCounter } from '../../module_layers/treatment_plan/frontend/utils/pendingCounter'
import registerPendingCounterPlugin from '../../module_layers/treatment_plan/frontend/plugins/pending.client'

function parseHref(href: string) {
  const url = new URL(href, 'http://localhost')
  return { path: url.pathname, params: url.searchParams }
}

describe('treatment_plan pending counter', () => {
  it('declares its own id, module and permission', () => {
    expect(treatmentPlanPendingCounter.id).toBe('plans')
    expect(treatmentPlanPendingCounter.module).toBe('treatment_plan')
    expect(treatmentPlanPendingCounter.permission).toBe(PERMISSIONS.treatmentPlans.read)
  })

  it('count and link share tab=sin_cita', () => {
    const q = treatmentPlanPendingCounter.buildQuery()
    const link = parseHref(q.to)
    const api = parseHref(q.apiUrls[0]!)
    expect(link.path).toBe('/treatment-plans')
    expect(api.path).toBe('/api/v1/treatment_plan/treatment-plans/pipeline')
    expect(link.params.get('tab')).toBe('sin_cita')
    expect(api.params.get('tab')).toBe('sin_cita')
  })

  it('registers itself on the host registry from its plugin', async () => {
    clearPendingCounters()
    await registerPendingCounterPlugin(useNuxtApp())
    expect(listPendingCounters().map(c => c.id)).toContain('plans')
    clearPendingCounters()
  })
})
