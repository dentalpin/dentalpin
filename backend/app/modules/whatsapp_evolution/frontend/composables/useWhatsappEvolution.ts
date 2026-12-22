import type { ApiResponse } from '~~/app/types'

export interface EvolutionSettings {
  server_configured: boolean
  instance_name: string | null
  state: string | null
  is_active: boolean
  connected_number: string | null
  profile_name: string | null
  last_delivery_at: string | null
  last_error: string | null
}

export interface EvolutionConnect {
  state: string
  qr: string | null
}

export function useWhatsappEvolution() {
  const api = useApi()
  const settings = ref<EvolutionSettings | null>(null)
  const loading = ref(false)

  async function fetchSettings(silent = false) {
    if (!silent) loading.value = true
    try {
      const res = await api.get<ApiResponse<EvolutionSettings>>('/api/v1/whatsapp_evolution/settings')
      settings.value = res.data
    } finally {
      loading.value = false
    }
  }

  async function connect(): Promise<EvolutionConnect> {
    const res = await api.post<ApiResponse<EvolutionConnect>>('/api/v1/whatsapp_evolution/connect', {}, { errorToast: false })
    return res.data
  }

  async function disconnect() {
    const res = await api.post<ApiResponse<EvolutionSettings>>('/api/v1/whatsapp_evolution/disconnect', {}, { errorToast: false })
    settings.value = res.data
  }

  async function sendTest(toNumber: string): Promise<{ success: boolean, error: string | null }> {
    const res = await api.post<ApiResponse<{ success: boolean, error: string | null }>>(
      '/api/v1/whatsapp_evolution/test',
      { to_number: toNumber },
      { errorToast: false }
    )
    return res.data
  }

  return { settings, loading, fetchSettings, connect, disconnect, sendTest }
}
