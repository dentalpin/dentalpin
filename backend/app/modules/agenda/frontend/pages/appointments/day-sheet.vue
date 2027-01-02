<script setup lang="ts">
import type { ApiResponse } from '~~/app/types'
import { clinicToday, parseDateOnly, toISODate } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'

definePageMeta({ middleware: 'auth' })

interface SheetLine { text: string, approximate: boolean }
interface SheetRow {
  kind: 'appointment' | 'gap'
  start: string
  end: string
  duration_minutes: number
  patient_name: string | null
  age: number | null
  treatments: string[]
  extras: Record<string, SheetLine[]>
}
interface SheetProfessional {
  professional_id: string
  name: string
  appointment_count: number
  rows: SheetRow[]
}
interface Sheet { date: string, fields: string[], show_treatment: boolean, print_recorded: boolean, professionals: SheetProfessional[] }
interface FieldInfo { key: string, available: boolean, allowed: boolean, permission: string }

const endpoint = '/api/v1/agenda/day-sheet'
const route = useRoute()
const api = useApi()
const { t, locale } = useI18n()
const { currentClinic } = useClinic()
const { professionals, fetchProfessionals } = useProfessionals()

const today = clinicToday(currentClinic.value?.timezone)
const day = ref<string>(typeof route.query.date === 'string' ? route.query.date : today)
const professionalId = ref<string>(typeof route.query.professional === 'string' ? route.query.professional : 'all')
const fieldInfo = ref<FieldInfo[]>([])
const chosen = ref<string[]>([])
const showTreatment = ref(true)
const sheet = ref<Sheet | null>(null)
const loading = ref(false)
const loadFailed = ref(false)
const printing = ref(false)
const printFailed = ref(false)

const visibleFields = computed(() => fieldInfo.value.filter(f => f.available))
const usableFields = computed(() => visibleFields.value.filter(f => f.allowed).map(f => f.key))
const preset = computed<'simple' | 'prep'>(() =>
  usableFields.value.length > 0 && usableFields.value.every(k => chosen.value.includes(k)) ? 'prep' : 'simple'
)
const professionalOptions = computed(() => [
  { value: 'all', label: t('appointments.daySheet.allProfessionals') },
  ...professionals.value.map(p => ({ value: p.id, label: `${p.first_name} ${p.last_name}`.trim() }))
])

function query(extra: Record<string, string> = {}): string {
  const params = new URLSearchParams({
    date: day.value,
    lang: locale.value,
    fields: chosen.value.join(','),
    treatment: String(showTreatment.value),
    ...extra
  })
  if (professionalId.value !== 'all') params.set('professional_id', professionalId.value)
  return params.toString()
}

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/
let loadGeneration = 0

async function load() {
  if (!ISO_DATE_RE.test(day.value)) return
  const current = ++loadGeneration
  loading.value = true
  loadFailed.value = false
  try {
    const response = await api.get<ApiResponse<Sheet>>(`${endpoint}?${query()}`)
    if (current !== loadGeneration) return
    sheet.value = response.data
  } catch {
    if (current === loadGeneration) loadFailed.value = true
  } finally {
    if (current === loadGeneration) loading.value = false
  }
}

function setPreset(value: string) {
  chosen.value = value === 'prep' ? [...usableFields.value] : []
  showTreatment.value = true
}

function toggleField(key: string, on: boolean | 'indeterminate') {
  chosen.value = on === true ? [...new Set([...chosen.value, key])] : chosen.value.filter(k => k !== key)
}

function shiftDay(delta: number) {
  const base = ISO_DATE_RE.test(day.value) ? day.value : today
  const d = parseDateOnly(base)
  d.setDate(d.getDate() + delta)
  day.value = toISODate(d)
}

async function printSheet() {
  if (printing.value) return
  printing.value = true
  printFailed.value = false
  // Open the tab while the click still counts as a user action.
  const tab = window.open('', '_blank')
  try {
    const response = await api.raw(`${endpoint}.pdf?${query()}`)
    if (!response.ok) throw new Error('Day sheet PDF failed')
    const url = URL.createObjectURL(await response.blob())
    if (tab) {
      tab.location.href = url
    } else {
      const link = document.createElement('a')
      link.href = url
      link.download = `day-sheet-${day.value}.pdf`
      link.click()
    }
    setTimeout(() => URL.revokeObjectURL(url), 60000)
  } catch {
    tab?.close()
    printFailed.value = true
  } finally {
    printing.value = false
  }
}

function clock(iso: string): string {
  return iso.slice(11, 16)
}

const dayLabel = computed(() => {
  if (!ISO_DATE_RE.test(day.value)) return ''
  const parsed = parseDateOnly(day.value)
  if (Number.isNaN(parsed.getTime())) return ''
  return new Intl.DateTimeFormat(intlLocale(locale.value), { dateStyle: 'full' }).format(parsed)
})

onMounted(async () => {
  await fetchProfessionals()
  try {
    const response = await api.get<ApiResponse<FieldInfo[]>>(`${endpoint}/fields`)
    fieldInfo.value = response.data
  } catch {
    fieldInfo.value = []
  }
})
watch([day, professionalId, chosen, showTreatment], load, { immediate: true, deep: true })
</script>

<template>
  <div class="flex flex-col gap-4 w-full min-w-0">
    <PageHeader :title="t('appointments.daySheet.title')">
      <template #actions>
        <UButton
          color="neutral"
          variant="outline"
          icon="i-lucide-arrow-left"
          to="/appointments"
        >
          {{ t('appointments.daySheet.back') }}
        </UButton>
        <UButton
          data-testid="day-sheet-print"
          icon="i-lucide-printer"
          :loading="printing"
          @click="printSheet"
        >
          {{ t('appointments.daySheet.print') }}
        </UButton>
      </template>
    </PageHeader>

    <div class="flex flex-wrap items-end gap-4">
      <UFormField :label="t('appointments.daySheet.professional')">
        <USelect
          v-model="professionalId"
          :items="professionalOptions"
          value-key="value"
          label-key="label"
          class="min-w-56"
        />
      </UFormField>
      <UFormField :label="t('appointments.daySheet.day')">
        <div class="flex items-center gap-1">
          <UButton
            color="neutral"
            variant="ghost"
            icon="i-lucide-chevron-left"
            :aria-label="t('appointments.daySheet.previousDay')"
            @click="shiftDay(-1)"
          />
          <UInput
            v-model="day"
            type="date"
          />
          <UButton
            color="neutral"
            variant="ghost"
            icon="i-lucide-chevron-right"
            :aria-label="t('appointments.daySheet.nextDay')"
            @click="shiftDay(1)"
          />
        </div>
      </UFormField>
      <UFormField :label="t('appointments.daySheet.content')">
        <SegmentedControl
          :model-value="preset"
          :options="[
            { value: 'simple', label: t('appointments.daySheet.presetSimple') },
            { value: 'prep', label: t('appointments.daySheet.presetPrep') }
          ]"
          @update:model-value="setPreset"
        />
      </UFormField>
    </div>

    <div class="flex flex-wrap gap-x-6 gap-y-2">
      <UCheckbox
        v-model="showTreatment"
        :label="t('appointments.daySheet.showTreatment')"
        data-testid="day-sheet-field-treatment"
      />
      <UCheckbox
        v-for="f in visibleFields"
        :key="f.key"
        :model-value="chosen.includes(f.key)"
        :disabled="!f.allowed"
        :label="t(`appointments.daySheet.fields.${f.key}`)"
        :description="f.allowed ? undefined : t('appointments.daySheet.notAllowed')"
        :data-testid="`day-sheet-field-${f.key}`"
        @update:model-value="(v) => toggleField(f.key, v)"
      />
    </div>

    <UAlert
      color="warning"
      variant="subtle"
      icon="i-lucide-shield-alert"
      :title="sheet?.print_recorded ? t('appointments.daySheet.privacyNoticeRecorded') : t('appointments.daySheet.privacyNotice')"
    />
    <UAlert
      v-if="loadFailed"
      color="error"
      variant="subtle"
      :title="t('appointments.daySheet.loadError')"
    />
    <UAlert
      v-if="printFailed"
      color="error"
      variant="subtle"
      :title="t('appointments.daySheet.printError')"
    />

    <USkeleton
      v-if="loading && !sheet"
      class="h-40 w-full"
    />
    <p
      v-else-if="sheet && sheet.professionals.length === 0"
      class="text-subtle"
    >
      {{ t('appointments.daySheet.empty') }}
    </p>
    <section
      v-for="p in sheet?.professionals ?? []"
      :key="p.professional_id"
      class="rounded-lg border border-default overflow-hidden"
    >
      <header class="flex items-baseline justify-between px-4 py-3 bg-elevated">
        <h2 class="font-semibold">
          {{ p.name }}
        </h2>
        <span class="text-caption text-subtle">
          {{ dayLabel }} · {{ t('appointments.daySheet.count', { count: p.appointment_count }) }}
        </span>
      </header>
      <table class="w-full text-sm">
        <thead>
          <tr class="text-left text-caption text-subtle">
            <th class="px-4 py-2 w-24">
              {{ t('appointments.daySheet.time') }}
            </th>
            <th class="px-2 py-2">
              {{ t('appointments.daySheet.patient') }}
            </th>
            <th
              v-if="sheet?.show_treatment !== false"
              class="px-2 py-2"
            >
              {{ t('appointments.daySheet.treatment') }}
            </th>
            <th
              v-if="sheet && sheet.fields.length"
              class="px-2 py-2"
            >
              {{ t('appointments.daySheet.extra') }}
            </th>
          </tr>
        </thead>
        <tbody>
          <template
            v-for="(row, i) in p.rows"
            :key="i"
          >
            <tr
              v-if="row.kind === 'gap'"
              class="text-subtle italic bg-muted/40"
            >
              <td class="px-4 py-1.5">
                {{ clock(row.start) }}
              </td>
              <td
                :colspan="(sheet?.show_treatment !== false ? 1 : 0) + (sheet && sheet.fields.length ? 1 : 0) + 1"
                class="px-2 py-1.5"
              >
                {{ t('appointments.daySheet.gap', { minutes: row.duration_minutes }) }}
              </td>
            </tr>
            <tr
              v-else
              class="border-t border-default align-top"
            >
              <td class="px-4 py-2 font-semibold whitespace-nowrap">
                {{ clock(row.start) }}
                <div class="text-caption font-normal text-subtle">
                  {{ row.duration_minutes }} min
                </div>
              </td>
              <td class="px-2 py-2">
                <div class="font-semibold">
                  {{ row.patient_name ?? t('appointments.daySheet.noPatient') }}
                </div>
                <div class="text-caption text-subtle">
                  <span v-if="row.age !== null">{{ t('appointments.daySheet.years', { count: row.age }) }}</span>
                </div>
              </td>
              <td
                v-if="sheet?.show_treatment !== false"
                class="px-2 py-2"
              >
                <span v-if="row.treatments.length">{{ row.treatments.join(' · ') }}</span>
                <span
                  v-else
                  class="text-subtle"
                >{{ t('appointments.daySheet.none') }}</span>
              </td>
              <td
                v-if="sheet && sheet.fields.length"
                class="px-2 py-2"
              >
                <ul class="space-y-0.5 text-caption">
                  <template v-for="key in sheet.fields">
                    <li
                      v-for="(line, j) in row.extras[key] ?? []"
                      :key="`${key}-${j}`"
                    >
                      <b>{{ t(`appointments.daySheet.fields.${key}`) }}:</b>
                      {{ line.text }}<span v-if="line.approximate"> *</span>
                    </li>
                  </template>
                </ul>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </section>
    <p
      v-if="sheet && sheet.professionals.some(p => p.rows.some(r => Object.values(r.extras).some(l => l.some(x => x.approximate))))"
      class="text-caption text-subtle"
    >
      * {{ t('appointments.daySheet.approximate') }}
    </p>
  </div>
</template>
