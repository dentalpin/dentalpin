import type { ApiResponse } from '~/types'

export interface GlobalSearchHit {
  id: string
  title: string
  subtitle: string | null
  date: string | null
  amount: string | null
  to: string
}

export interface GlobalSearchGroup {
  key: string
  label: string
  hits: GlobalSearchHit[]
  has_more: boolean
}

interface GlobalSearchResponse {
  groups: GlobalSearchGroup[]
}

export const GLOBAL_SEARCH_MIN_LENGTH = 2
const DEBOUNCE_MS = 250

/**
 * Debounced record search (#1875).
 *
 * The typed text goes in the request body, never in a URL or in the page
 * address, and it is kept only in this component's memory.
 */
export function useGlobalSearch() {
  const api = useApi()

  const query = ref('')
  const groups = ref<GlobalSearchGroup[]>([])
  const loading = ref(false)
  const failed = ref(false)
  // True once a request for the current text finished, so the "nothing
  // found" message does not flash while the first one is in flight.
  const searched = ref(false)

  let timer: ReturnType<typeof setTimeout> | null = null
  let controller: AbortController | null = null

  function cancel() {
    if (timer) clearTimeout(timer)
    timer = null
    controller?.abort()
    controller = null
  }

  function reset() {
    cancel()
    query.value = ''
    groups.value = []
    loading.value = false
    failed.value = false
    searched.value = false
  }

  async function run(text: string) {
    controller?.abort()
    const current = new AbortController()
    controller = current
    loading.value = true
    failed.value = false
    try {
      const res = await api.post<ApiResponse<GlobalSearchResponse>>(
        '/api/v1/search',
        { q: text },
        { signal: current.signal, errorToast: false }
      )
      if (current.signal.aborted) return
      groups.value = res.data.groups
      searched.value = true
    } catch {
      if (current.signal.aborted) return
      groups.value = []
      failed.value = true
      searched.value = true
    } finally {
      if (controller === current) loading.value = false
    }
  }

  watch(query, (value) => {
    cancel()
    const text = value.trim()
    if (text.length < GLOBAL_SEARCH_MIN_LENGTH) {
      groups.value = []
      loading.value = false
      failed.value = false
      searched.value = false
      return
    }
    loading.value = true
    timer = setTimeout(() => run(text), DEBOUNCE_MS)
  })

  onBeforeUnmount(cancel)

  return { query, groups, loading, failed, searched, reset }
}
