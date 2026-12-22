import type { ApiResponse } from '~~/app/types'

export interface KapsoSettings {
  phone_number_id: string | null
  business_account_id: string | null
  display_phone_number: string | null
  has_api_key: boolean
  has_webhook_secret: boolean
  is_active: boolean
  is_verified: boolean
  last_verified_at: string | null
  last_template_sync_at: string | null
}

export interface KapsoTemplate {
  name: string
  language: string
  status: string
  category: string | null
  synced_at: string | null
}

export interface KapsoTemplateMapping {
  notification_type: string
  template_name: string
  template_language: string
  locale: string
  status: string
}

const BASE = '/api/v1/whatsapp_kapso'

export function useKapso() {
  const api = useApi()
  const settings = useState<KapsoSettings | null>('kapso:settings', () => null)
  const templates = useState<KapsoTemplate[]>('kapso:templates', () => [])
  const loading = ref(false)
  const saving = ref(false)
  const syncing = ref(false)

  async function fetchSettings() {
    loading.value = true
    try {
      const res = await api.get<ApiResponse<KapsoSettings>>(`${BASE}/settings`)
      settings.value = res.data
    } finally {
      loading.value = false
    }
  }

  async function saveSettings(payload: Record<string, unknown>) {
    saving.value = true
    try {
      // The settings page toasts errorDetail(e) in its own catch.
      const res = await api.put<ApiResponse<KapsoSettings>>(`${BASE}/settings`, payload, { errorToast: false })
      settings.value = res.data
      return true
    } finally {
      saving.value = false
    }
  }

  async function syncTemplates() {
    syncing.value = true
    try {
      const res = await api.post<ApiResponse<KapsoTemplate[]>>(`${BASE}/templates/sync`, {}, { errorToast: false })
      templates.value = res.data
      return res.data
    } finally {
      syncing.value = false
    }
  }

  // The backend stores the mapping under the locale the template's own
  // language serves (en_US -> en) and answers with it and the status.
  async function mapTemplate(notificationType: string, templateName: string, templateLanguage: string) {
    const res = await api.post<ApiResponse<KapsoTemplateMapping>>(`${BASE}/templates/map`, {
      notification_type: notificationType,
      template_name: templateName,
      template_language: templateLanguage
    }, { errorToast: false })
    return res.data
  }

  async function testConnection(toNumber: string, templateName: string, language: string) {
    const res = await api.post<ApiResponse<{ success: boolean, error: string | null }>>(
      `${BASE}/test`,
      { to_number: toNumber, template_name: templateName, language },
      { errorToast: false }
    )
    return res.data
  }

  return {
    settings,
    templates,
    loading,
    saving,
    syncing,
    fetchSettings,
    saveSettings,
    syncTemplates,
    mapTemplate,
    testConnection
  }
}
