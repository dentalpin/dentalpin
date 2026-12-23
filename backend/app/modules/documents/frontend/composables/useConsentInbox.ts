export type ConsentInboxStatus = 'missing' | 'pending' | 'signed' | 'revoked'

export interface ConsentInboxRow {
  key: string
  status: ConsentInboxStatus
  patient: { id: string, name: string, age: number | null, is_minor: boolean }
  treatment: { id: string, name: string | null } | null
  appointment: { id: string, start: string } | null
  template: { id: string, title: string | null } | null
  professional: { id: string, name: string } | null
  document: {
    id: string
    title: string
    purpose: string | null
    created_at: string
    evidence_at: string | null
    link_state: 'valid' | 'expired' | 'none' | null
  } | null
}

export interface ConsentInboxPage {
  data: ConsentInboxRow[]
  total: number
  page: number
  page_size: number
}

export type ConsentInboxSummary = Record<ConsentInboxStatus, number>

export interface ConsentInboxFilters {
  q?: string
  professional_id?: string | null
  from?: string
  to?: string
}

function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== '') search.set(key, String(value))
  }
  return search.toString()
}

/** One definition on the server; the page only asks for it. */
export function useConsentInbox() {
  const api = useApi()

  function inbox(status: ConsentInboxStatus, filters: ConsentInboxFilters, page: number, pageSize = 20) {
    const qs = query({ status, ...filters, page, page_size: pageSize })
    return api.get<ConsentInboxPage>(`/api/v1/documents/consents/inbox?${qs}`)
  }

  async function summary(filters: ConsentInboxFilters): Promise<ConsentInboxSummary> {
    const response = await api.get<{ data: ConsentInboxSummary }>(
      `/api/v1/documents/consents/inbox/summary?${query({ ...filters })}`
    )
    return response.data
  }

  return { inbox, summary }
}
