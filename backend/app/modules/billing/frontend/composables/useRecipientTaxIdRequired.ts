import type { ApiResponse } from '~~/app/types'

// Creation pages have no invoice detail yet. Keep the default rule unless
// billing explicitly delegates the decision to a country hook.
export function useRecipientTaxIdRequired() {
  const api = useApi()
  const required = ref(true)

  onMounted(async () => {
    try {
      const { data } = await api.get<ApiResponse<{ recipient_tax_id_required: boolean }>>(
        '/api/v1/billing/issue-requirements', { errorToast: false }
      )
      required.value = data.recipient_tax_id_required !== false
    } catch {
      // A lookup failure must not block drafting. Detail checks again.
    }
  })

  return required
}
