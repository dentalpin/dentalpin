import type { useManualWhatsApp } from './useManualWhatsApp'

type TrayApi = ReturnType<typeof useManualWhatsApp>

export function useDraftSequence(api: TrayApi, refresh: () => Promise<void>, report: (key: string) => void) {
  const active = ref(false)
  const asking = ref(false)
  const position = ref(0)
  const total = ref(0)
  let current: string | undefined
  let disposed = false

  function returned() {
    if (current && !document.hidden) asking.value = true
  }

  function stop() {
    current = undefined
    asking.value = false
    active.value = false
  }

  onMounted(() => {
    window.addEventListener('focus', returned)
    document.addEventListener('visibilitychange', returned)
  })
  onUnmounted(() => {
    disposed = true
    stop()
    window.removeEventListener('focus', returned)
    document.removeEventListener('visibilitychange', returned)
  })

  async function advance(confirmed: boolean) {
    if (confirmed ? !asking.value || !current : active.value) return
    const previous = current
    current = undefined
    asking.value = false
    active.value = true
    // Reserve a tab while we still have the user's click. A blocked tab
    // must never navigate away from the tray or imply a declaration.
    const popup = window.open('about:blank', '_blank')
    if (popup) popup.opener = null
    try {
      if (confirmed && previous) {
        await api.action('mark_sent', [previous])
        await refresh()
      } else {
        position.value = 0
      }
      const { data } = await api.tray(1)
      if (!position.value) total.value = data.total
      const first = data.items[0]
      if (!data.enabled || !first || disposed || position.value >= total.value) {
        popup?.close()
        stop()
        return
      }
      if (first.budget_id || first.invoice_id) {
        popup?.close()
        stop()
        report('openPdfFirst')
        return
      }
      if (!popup || popup.closed) {
        report('popupBlocked')
        stop()
        return
      }
      const { data: url } = await api.open(first.id)
      if (disposed) {
        popup.close()
        return
      }
      popup.location.replace(url)
      position.value++
      current = first.id
      // Some browsers open a background tab and never fire focus.
      if (document.hasFocus()) returned()
    } catch {
      popup?.close()
      stop()
      report(confirmed && previous ? 'actionError' : 'openError')
      await refresh()
    }
  }

  return { active, asking, position, total, advance, stop }
}
