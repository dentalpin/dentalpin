<script setup lang="ts">
import type { Appointment } from '~~/app/types'
import { parseWallClock } from '~~/app/utils/wallClock'
import { PERMISSIONS } from '~~/app/config/permissions'
import { errorDetail } from '~~/app/utils/error'
import { intlLocale } from '~~/app/utils/intlLocale'

defineProps<{ ctx?: unknown }>()

const { t, locale } = useI18n()
const { can } = usePermissions()
const {
  laterDay,
  tomorrowUnconfirmed,
  tomorrowLoaded,
  fetchTomorrowUnconfirmed,
  removeTomorrowUnconfirmed
} = useHomeAgenda()
const { transition } = useAppointments()
const toast = useToast()

const pending = computed(() => !tomorrowLoaded.value)
const canWrite = computed(() => can(PERMISSIONS.appointments.write))
const busyIds = ref<Set<string>>(new Set())

const title = computed(() => {
  if (!laterDay.value) return t('dashboard.unconfirmed.title')
  const date = parseWallClock(laterDay.value + 'T12:00')
  const weekday = date.toLocaleDateString(intlLocale(locale.value), { weekday: 'long' })
  return t('agendaReminders.day', { day: weekday + ' ' + date.getDate() })
})

type Channel = 'email' | 'whatsapp'
type Preview = { channels: Channel[], contacts: Record<string, Record<Channel | 'phone', boolean>> }
type Result = { prepared: string[], skipped: Record<string, string> }
const api = useApi()
const base = '/api/v1/notifications/appointment-reminders'
const preview = ref<Preview>()
const canSend = computed(() => can(PERMISSIONS.notifications.send))
const selected = ref<string[]>([])
const action = ref('')
const applying = ref(false)
const options = computed(() => {
  const values: string[] = []
  if (canSend.value && preview.value?.channels.length) values.push(...preview.value.channels, 'auto')
  if (canWrite.value) values.push('confirm')
  return values.map(value => ({ value, label: t('agendaReminders.' + value) }))
})
const icons = [
  { field: 'whatsapp', icon: 'i-lucide-message-circle', label: 'optedIn' },
  { field: 'email', icon: 'i-lucide-mail', label: 'mail' },
  { field: 'phone', icon: 'i-lucide-phone', label: 'phone' }
] as const

watch([tomorrowUnconfirmed, canSend], async ([rows, send], _, cleanup) => {
  let stale = false
  cleanup(() => {
    stale = true
  })
  selected.value = selected.value.filter(id => rows.some(row => row.id === id))
  if (!send || !rows.length) {
    preview.value = undefined
    return
  }
  try {
    const response = await api.post<{ data: Preview }>(base + '/preview', {
      appointment_ids: rows.map(row => row.id)
    }, { errorToast: false })
    if (!stale) preview.value = response.data
  } catch {
    if (!stale) preview.value = undefined
  }
}, { immediate: true })

async function apply() {
  if (applying.value || !selected.value.length || !options.value.some(item => item.value === action.value)) return
  applying.value = true
  const ids = [...selected.value]
  const confirming = action.value === 'confirm'
  let result: Result = { prepared: [], skipped: {} }
  try {
    if (confirming) {
      for (const id of ids) {
        try {
          await transition(id, 'confirmed')
          result.prepared.push(id)
        } catch {
          result.skipped[id] = 'error'
        }
      }
      for (const id of result.prepared) removeTomorrowUnconfirmed(id)
    } else {
      result = (await api.post<{ data: Result }>(base, {
        appointment_ids: ids,
        channels: action.value === 'auto' ? null : [action.value]
      }, { errorToast: false })).data
    }
  } catch {
    result.skipped = Object.fromEntries(ids.map(id => [id, 'error']))
  } finally {
    applying.value = false
  }
  selected.value = Object.keys(result.skipped)
  const counts = new Map<string, number>()
  for (const reason of Object.values(result.skipped)) counts.set(reason, (counts.get(reason) ?? 0) + 1)
  toast.add({
    title: t(confirming ? 'agendaReminders.confirmed' : 'agendaReminders.prepared', {
      done: result.prepared.length, skipped: selected.value.length
    }),
    description: [...counts].map(([reason, n]) => t('agendaReminders.' + reason) + ' (' + n + ')').join(' · '),
    color: counts.size ? 'warning' : 'success'
  })
}

// Refetch on every mount: Home has no <KeepAlive>, and the shared state
// outlives navigation. Cached rows stay on screen while it loads.
onMounted(() => {
  fetchTomorrowUnconfirmed()
})

async function confirm(a: Appointment) {
  if (!canWrite.value || busyIds.value.has(a.id)) return
  const next = new Set(busyIds.value)
  next.add(a.id)
  busyIds.value = next
  try {
    await transition(a.id, 'confirmed')
    removeTomorrowUnconfirmed(a.id)
  } catch (e) {
    toast.add({
      title: t('dashboard.unconfirmed.confirmError'),
      description: errorDetail(e),
      color: 'error'
    })
  } finally {
    const post = new Set(busyIds.value)
    post.delete(a.id)
    busyIds.value = post
  }
}

function formatTime(iso: string): string {
  return parseWallClock(iso).toLocaleTimeString(intlLocale(locale.value), { hour: '2-digit', minute: '2-digit' })
}

function isoDay(iso: string): string {
  const d = parseWallClock(iso)
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function appointmentHref(a: Appointment): string {
  return `/appointments?highlight=${a.id}&date=${isoDay(a.start_time)}`
}
</script>

<template>
  <SectionCard
    icon="i-lucide-calendar-check"
    icon-role="warning"
    :title="title"
  >
    <div
      v-if="pending"
      class="space-y-2"
    >
      <USkeleton class="h-10 w-full" />
      <USkeleton class="h-10 w-full" />
    </div>

    <EmptyState
      v-else-if="tomorrowUnconfirmed.length === 0"
      icon="i-lucide-check-check"
      :title="t('agendaReminders.empty')"
    />

    <div v-else>
      <div
        v-if="options.length"
        class="flex flex-wrap items-center gap-2 pb-3"
      >
        <UCheckbox
          :label="t('agendaReminders.all')"
          :disabled="applying"
          :model-value="selected.length === tomorrowUnconfirmed.length ? true : selected.length ? 'indeterminate' : false"
          @update:model-value="v => selected = v ? tomorrowUnconfirmed.map(row => row.id) : []"
        />
        <USelect
          v-model="action"
          class="min-w-36 flex-1"
          :placeholder="t('agendaReminders.action')"
          :aria-label="t('agendaReminders.action')"
          :items="options"
          :disabled="applying"
        />
        <UButton
          :label="t('agendaReminders.apply', { count: selected.length })"
          :loading="applying"
          :disabled="!selected.length || !options.some(item => item.value === action) || !!busyIds.size"
          @click="apply"
        />
      </div>
      <ul
        class="divide-y divide-[var(--color-border-subtle)]"
      >
        <li
          v-for="a in tomorrowUnconfirmed"
          :key="a.id"
          class="flex items-center gap-3"
        >
          <UCheckbox
            v-if="options.length"
            :aria-label="t('agendaReminders.select', { name: a.patient?.first_name + ' ' + formatTime(a.start_time) })"
            :disabled="applying"
            :model-value="selected.includes(a.id)"
            @update:model-value="v => selected = v ? [...selected, a.id] : selected.filter(id => id !== a.id)"
          />
          <ListRow
            class="min-w-0 flex-1"
            :to="appointmentHref(a)"
          >
            <template #leading>
              <span class="text-ui tnum text-default w-12">
                {{ formatTime(a.start_time) }}
              </span>
            </template>
            <template #title>
              {{ a.patient?.first_name }} {{ a.patient?.last_name }}
            </template>
            <template #subtitle>
              <template
                v-for="item in icons"
                :key="item.field"
              >
                <span
                  v-if="preview?.contacts[a.id]?.[item.field]"
                  :title="t('agendaReminders.' + item.label)"
                  class="me-1 inline-flex align-middle text-muted"
                  role="img"
                  :aria-label="t('agendaReminders.' + item.label)"
                >
                  <UIcon :name="item.icon" />
                </span>
              </template>
              <span v-if="a.professional">
                {{ a.professional.first_name }} {{ a.professional.last_name }}
              </span>
              <span
                v-if="a.cabinet"
                class="ms-1 text-subtle"
              >
                · {{ a.cabinet }}
              </span>
            </template>
            <template
              v-if="canWrite"
              #actions
            >
              <UButton
                size="xs"
                variant="soft"
                color="primary"
                :loading="busyIds.has(a.id)"
                :disabled="applying"
                icon="i-lucide-check"
                @click.stop.prevent="confirm(a)"
              >
                {{ t('dashboard.unconfirmed.confirm') }}
              </UButton>
            </template>
          </ListRow>
        </li>
      </ul>
    </div>
  </SectionCard>
</template>
