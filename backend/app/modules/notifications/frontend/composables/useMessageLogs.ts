import type { ApiResponse, PaginatedResponse } from '~~/app/types'

export const MESSAGES_PATH = '/messages'

export type MessageDirection = 'outbound' | 'inbound' | 'all'
export type SkipCategory = 'consent' | 'contact' | 'channel' | 'visit' | 'cancelled' | 'other'

export interface MessageLogItem {
  id: string
  clinic_id: string
  channel: string
  direction: 'outbound' | 'inbound'
  to_address: string
  patient_id: string | null
  patient_name: string | null
  template_key: string
  subject: string | null
  status: string
  status_reason: string | null
  skip_category: SkipCategory | null
  attempts: number
  max_attempts: number
  next_attempt_at: string | null
  provider: string | null
  provider_message_id: string | null
  error_message: string | null
  sent_manually: boolean
  created_at: string
  sent_at: string | null
  delivered_at: string | null
  read_at: string | null
  triggered_by_event: string | null
  triggered_by_user_id: string | null
}

export interface MessageLogsSummary {
  days: number
  /** Clinic-local first day (YYYY-MM-DD) of the `days` window. */
  since: string
  failed: number
  failed_last_7_days: number
  pending: number
  skipped_consent: number
  total: number
  by_status: Record<string, number>
}

export type ChannelConsentState
  = | 'allowed'
    | 'blocked_by_patient'
    | 'unverified_consent'
    | 'missing_contact'

export interface ChannelConsentStatus {
  channel: 'email' | 'whatsapp' | 'sms'
  status: ChannelConsentState
  enabled: boolean
  has_contact: boolean
  opt_in_at: string | null
  verified: boolean | null
  channel_configured: boolean
}

export interface PatientConsentStatus {
  patient_id: string
  do_not_contact: boolean
  has_verified_consents: boolean
  channels: ChannelConsentStatus[]
  blocked_types: string[]
  preferences: Record<string, boolean>
  preferred_locale: string | null
}

export interface MessageLogsQuery {
  page?: number
  page_size?: number
  patient_id?: string
  channel?: string
  status?: string
  template_key?: string
  direction?: MessageDirection
  date_from?: string
  date_to?: string
  patient_search?: string
  skip_category?: 'consent'
}

export function useMessageLogs() {
  const api = useApi()
  const badges = useNavigationBadges()

  function buildQuery(params: Record<string, string | number | undefined | null>): string {
    const search = new URLSearchParams()
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && String(value).trim() !== '') {
        search.set(key, String(value))
      }
    }
    const qs = search.toString()
    return qs ? `?${qs}` : ''
  }

  async function listLogs(query: MessageLogsQuery): Promise<PaginatedResponse<MessageLogItem>> {
    const qs = buildQuery({
      page: query.page ?? 1,
      page_size: query.page_size ?? 20,
      patient_id: query.patient_id,
      channel: query.channel,
      status: query.status,
      template_key: query.template_key,
      direction: query.direction ?? 'outbound',
      date_from: query.date_from,
      date_to: query.date_to,
      patient_search: query.patient_search,
      skip_category: query.skip_category
    })
    return await api.get<PaginatedResponse<MessageLogItem>>(`/api/v1/notifications/logs${qs}`)
  }

  async function getSummary(opts: {
    days?: number
    patient_id?: string
    direction?: MessageDirection
  } = {}): Promise<ApiResponse<MessageLogsSummary>> {
    const qs = buildQuery({
      days: opts.days ?? 30,
      patient_id: opts.patient_id,
      direction: opts.direction ?? 'outbound'
    })
    return await api.get<ApiResponse<MessageLogsSummary>>(`/api/v1/notifications/logs/summary${qs}`)
  }

  async function getFailedCount(days = 7): Promise<ApiResponse<number>> {
    return await api.get<ApiResponse<number>>(`/api/v1/notifications/logs/failed-count?days=${days}`, {
      errorToast: false
    })
  }

  async function refreshFailedBadge(): Promise<void> {
    try {
      const res = await getFailedCount(7)
      badges.value[MESSAGES_PATH] = res.data > 0 ? res.data : undefined
    } catch {
      badges.value[MESSAGES_PATH] = undefined
    }
  }

  async function retryMessage(id: string): Promise<ApiResponse<MessageLogItem>> {
    const res = await api.post<ApiResponse<MessageLogItem>>(
      `/api/v1/notifications/messages/${id}/retry`,
      {},
      { errorToast: false }
    )
    void refreshFailedBadge()
    return res
  }

  async function cancelMessage(id: string): Promise<ApiResponse<MessageLogItem>> {
    const res = await api.post<ApiResponse<MessageLogItem>>(
      `/api/v1/notifications/messages/${id}/cancel`,
      {},
      { errorToast: false }
    )
    void refreshFailedBadge()
    return res
  }

  async function getPatientConsentStatus(patientId: string): Promise<ApiResponse<PatientConsentStatus>> {
    return await api.get<ApiResponse<PatientConsentStatus>>(
      `/api/v1/notifications/patients/${patientId}/consent-status`,
      { errorToast: false }
    )
  }

  return {
    listLogs,
    getSummary,
    getFailedCount,
    refreshFailedBadge,
    retryMessage,
    cancelMessage,
    getPatientConsentStatus
  }
}
