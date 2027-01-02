<script setup lang="ts">
import type { Patient, ApiResponse } from '~~/app/types'
import { intlLocale } from '~~/app/utils/intlLocale'

defineProps<{ ctx?: unknown }>()

const { t, locale } = useI18n()
const api = useApi()

type RecentPatient = Patient & { last_visit?: string | null }

const patients = ref<RecentPatient[]>([])
const pending = ref(true)

async function load() {
  try {
    const res = await api.get<ApiResponse<RecentPatient[]>>('/api/v1/patients/recent?limit=6')
    patients.value = res.data
  } catch {
    patients.value = []
  } finally {
    pending.value = false
  }
}

onMounted(load)
onActivated(load)

function initials(p: Patient): string {
  return [p.first_name?.[0], p.last_name?.[0]].filter(Boolean).join('').toUpperCase() || '?'
}

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
}

// Calendar days, not 24 h blocks: a visit this morning reads "today" all
// day, and last night's reads "yesterday".
function whenLabel(iso: string): string {
  const visit = new Date(iso)
  const days = Math.round((startOfDay(new Date()) - startOfDay(visit)) / 86_400_000)
  if (days >= 30) {
    return visit.toLocaleDateString(intlLocale(locale.value), { day: 'numeric', month: 'short', year: 'numeric' })
  }
  const rtf = new Intl.RelativeTimeFormat(intlLocale(locale.value), { numeric: 'auto' })
  return rtf.format(-Math.max(days, 0), 'day')
}

function visitLabel(p: RecentPatient): string {
  return p.last_visit
    ? t('dashboard.recent.lastVisit', { when: whenLabel(p.last_visit) })
    : t('dashboard.recent.noVisit')
}
</script>

<template>
  <SectionCard
    icon="i-lucide-users"
    icon-role="info"
    :title="t('dashboard.recent.title')"
  >
    <template #actions>
      <UButton
        to="/patients"
        variant="ghost"
        color="neutral"
        size="xs"
        trailing-icon="i-lucide-arrow-right"
        :aria-label="t('nav.patients')"
      />
    </template>

    <div
      v-if="pending"
      class="space-y-2"
    >
      <USkeleton
        v-for="i in 3"
        :key="i"
        class="h-10 w-full"
      />
    </div>

    <EmptyState
      v-else-if="patients.length === 0"
      icon="i-lucide-users"
      :title="t('dashboard.recent.empty')"
    />

    <ul
      v-else
      class="divide-y divide-[var(--color-border-subtle)]"
    >
      <li
        v-for="p in patients"
        :key="p.id"
      >
        <ListRow :to="`/patients/${p.id}`">
          <template #leading>
            <UAvatar
              :alt="`${p.first_name} ${p.last_name}`"
              :text="initials(p)"
              size="sm"
            />
          </template>
          <template #title>
            {{ p.first_name }} {{ p.last_name }}
          </template>
          <template #subtitle>
            <span dir="ltr">{{ p.phone || p.email || '—' }}</span>
          </template>
          <template #meta>
            <span class="text-caption text-subtle tnum">
              {{ visitLabel(p) }}
            </span>
          </template>
        </ListRow>
      </li>
    </ul>
  </SectionCard>
</template>
