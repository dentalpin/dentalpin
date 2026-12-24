import type { ApiResponse } from '~~/app/types'

export interface MessageContent {
  kind: 'email' | 'text'
  html: string | null
  text: string | null
  rerendered: boolean
}

export interface MessageDetail {
  id: string
  channel: string
  direction: 'outbound' | 'inbound'
  message_kind: string
  recipient: string
  patient_id: string | null
  template_key: string
  subject: string | null
  status: string
  status_reason: string | null
  error_message: string | null
  attempts: number
  max_attempts: number
  next_attempt_at: string | null
  provider: string | null
  provider_message_id: string | null
  sent_manually: boolean
  created_at: string
  sent_at: string | null
  delivered_at: string | null
  read_at: string | null
  triggered_by_event: string | null
  triggered_by_user_name: string | null
  content: MessageContent | null
  content_unavailable_reason: string | null
}

/** One communication message with its delivery state and content (#1611). */
export function useMessageDetail() {
  const api = useApi()
  const detail = ref<MessageDetail | null>(null)
  const loading = ref(false)
  const failed = ref(false)

  async function load(id: string) {
    loading.value = true
    failed.value = false
    detail.value = null
    try {
      const res = await api.get<ApiResponse<MessageDetail>>(`/api/v1/notifications/messages/${id}`)
      detail.value = res.data
    } catch {
      failed.value = true
    } finally {
      loading.value = false
    }
  }

  return { detail, loading, failed, load }
}
