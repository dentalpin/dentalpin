import type { ApiResponse, PaginatedResponse } from '~~/app/types'

export interface PerformedTreatmentRow {
  earned_entry_id: string
  treatment_id: string
  source_session_id: string | null
  patient_id: string
  patient_name: string
  treatment_name: string
  clinical_type: string
  session_description: string | null
  performed_at: string
  performed_by: string | null
  performed_by_name: string | null
  performed_by_is_professional: boolean
  suggested_professional_id: string | null
  suggested_professional_name: string | null
}

export interface ReassignPerformerItem {
  treatment_id: string
  source_session_id?: string | null
  performed_by?: string
}

export interface BulkReassignPerformerResponse {
  batch_id: string
  updated_count: number
  skipped_count: number
  total: number
}

export function usePerformerReassignment() {
  const api = useApi()

  async function fetchPerformedTreatments(filters?: {
    performed_by?: string | null
    date_from?: string | null
    date_to?: string | null
    patient_id?: string | null
    page?: number
    page_size?: number
  }): Promise<PaginatedResponse<PerformedTreatmentRow>> {
    const params = new URLSearchParams()
    if (filters?.performed_by) params.set('performed_by', filters.performed_by)
    if (filters?.date_from) params.set('date_from', filters.date_from)
    if (filters?.date_to) params.set('date_to', filters.date_to)
    if (filters?.patient_id) params.set('patient_id', filters.patient_id)
    if (filters?.page) params.set('page', String(filters.page))
    if (filters?.page_size) params.set('page_size', String(filters.page_size))
    const query = params.toString()
    return api.get<PaginatedResponse<PerformedTreatmentRow>>(
      `/api/v1/reports/performed-treatments${query ? `?${query}` : ''}`
    )
  }

  async function bulkReassignPerformer(
    items: ReassignPerformerItem[],
    performedBy?: string
  ): Promise<BulkReassignPerformerResponse> {
    const response = await api.post<ApiResponse<BulkReassignPerformerResponse>>(
      '/api/v1/reports/treatments/reassign-performer',
      { items, performed_by: performedBy } as Record<string, unknown>,
      { errorToast: false }
    )
    return response.data
  }

  return { fetchPerformedTreatments, bulkReassignPerformer }
}
