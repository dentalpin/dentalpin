import { defineComponent } from 'vue'
import { MESSAGES_PATH, useMessageLogs } from '../../composables/useMessageLogs'

export default defineComponent({
  setup() {
    const { currentClinic } = useClinicState()
    const badges = useNavigationBadges()
    const { getFailedCount } = useMessageLogs()
    let revision = 0
    let timer: ReturnType<typeof setInterval> | undefined

    async function refresh() {
      const request = ++revision
      try {
        const response = await getFailedCount(7)
        if (request === revision) {
          badges.value[MESSAGES_PATH] = response.data > 0 ? response.data : undefined
        }
      } catch {
        if (request === revision) {
          badges.value[MESSAGES_PATH] = undefined
        }
      }
    }

    onMounted(() => {
      watch(() => currentClinic.value?.id, () => {
        badges.value[MESSAGES_PATH] = undefined
        void refresh()
      }, { immediate: true })
      timer = setInterval(() => {
        void refresh()
      }, 60_000)
    })

    onUnmounted(() => {
      revision++
      clearInterval(timer)
      badges.value[MESSAGES_PATH] = undefined
    })

    return () => null
  }
})
