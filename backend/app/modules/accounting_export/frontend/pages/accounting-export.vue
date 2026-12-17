<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { PERMISSIONS } from '~~/app/config/permissions'
import { toISODate } from '~~/app/utils/wallClock'
import { useAccountingExport, type ExportFilters, type ExportPreview } from '../composables/useAccountingExport'

definePageMeta({ middleware: ['auth'] })

const { t } = useI18n()
const { can } = usePermissions()
const exportApi = useAccountingExport()

if (!can(PERMISSIONS.accountingExport.read)) {
  await navigateTo('/')
}

// --- Date presets (computed client-side; backend only takes concrete dates) ---
type Preset = { key: string, range: () => { from: string, to: string } }
const now = new Date()
const y = now.getFullYear()
const m = now.getMonth()
const q = Math.floor(m / 3)
const presets: Preset[] = [
  { key: 'currentMonth', range: () => ({ from: toISODate(new Date(y, m, 1)), to: toISODate(new Date(y, m + 1, 0)) }) },
  { key: 'previousMonth', range: () => ({ from: toISODate(new Date(y, m - 1, 1)), to: toISODate(new Date(y, m, 0)) }) },
  { key: 'currentQuarter', range: () => ({ from: toISODate(new Date(y, q * 3, 1)), to: toISODate(new Date(y, q * 3 + 3, 0)) }) },
  { key: 'previousQuarter', range: () => ({ from: toISODate(new Date(y, q * 3 - 3, 1)), to: toISODate(new Date(y, q * 3, 0)) }) },
  { key: 'yearToDate', range: () => ({ from: toISODate(new Date(y, 0, 1)), to: toISODate(now) }) },
  { key: 'custom', range: () => ({ from: dateFrom.value, to: dateTo.value }) }
]
const presetOptions = computed(() =>
  presets.map(p => ({ value: p.key, label: t(`accountingExport.presets.${p.key}`) }))
)

const selectedPreset = ref('previousMonth')
const dateFrom = ref('')
const dateTo = ref('')

const range = computed(() => {
  const p = presets.find(x => x.key === selectedPreset.value)!
  return p.range()
})
const isCustom = computed(() => selectedPreset.value === 'custom')

const preview = ref<ExportPreview | null>(null)
// The filters the shown preview was computed for. Download sends exactly
// these, so the ZIP always matches the figures on screen.
const previewFilters = ref<ExportFilters | null>(null)
const loadingPreview = ref(false)
const downloading = ref(false)

function filters(): ExportFilters {
  return { date_from: range.value.from || undefined, date_to: range.value.to || undefined }
}

function sameFilters(a: ExportFilters, b: ExportFilters) {
  return a.date_from === b.date_from && a.date_to === b.date_to
}

// A new period invalidates the preview: Download stays off until the new
// range is previewed.
watch(range, () => {
  if (previewFilters.value && !sameFilters(previewFilters.value, filters())) {
    preview.value = null
    previewFilters.value = null
  }
})

async function runPreview() {
  const requested = filters()
  loadingPreview.value = true
  try {
    const result = (await exportApi.preview(requested)).data
    // The period changed while the request was in flight: drop the answer.
    if (!sameFilters(requested, filters())) return
    preview.value = result
    previewFilters.value = requested
  } finally {
    loadingPreview.value = false
  }
}

async function download() {
  if (!previewFilters.value) return
  downloading.value = true
  try {
    await exportApi.download(previewFilters.value)
  } finally {
    downloading.value = false
  }
}

const invoiceCols = ['numero', 'fecha_emision', 'cliente', 'nif', 'base', 'cuota_iva', 'total', 'estado']
</script>

<template>
  <div class="container mx-auto p-4 space-y-4 max-w-4xl">
    <h1 class="text-h1">
      {{ t('accountingExport.title') }}
    </h1>
    <p class="text-subtle text-sm">
      {{ t('accountingExport.subtitle') }}
    </p>

    <UCard>
      <div class="flex flex-col sm:flex-row sm:items-end gap-3 flex-wrap">
        <UFormField
          :label="t('accountingExport.period')"
          class="w-full sm:w-auto"
        >
          <USelect
            v-model="selectedPreset"
            :items="presetOptions"
            class="w-full sm:w-56"
          />
        </UFormField>
        <template v-if="isCustom">
          <UFormField
            :label="t('accountingExport.from')"
            class="w-full sm:w-auto"
          >
            <input
              v-model="dateFrom"
              type="date"
              class="w-full sm:w-auto border rounded px-2 py-1.5"
            >
          </UFormField>
          <UFormField
            :label="t('accountingExport.to')"
            class="w-full sm:w-auto"
          >
            <input
              v-model="dateTo"
              type="date"
              class="w-full sm:w-auto border rounded px-2 py-1.5"
            >
          </UFormField>
        </template>
        <div class="flex gap-2 w-full sm:w-auto sm:ms-auto">
          <UButton
            icon="i-lucide-eye"
            variant="soft"
            block
            class="sm:w-auto"
            :loading="loadingPreview"
            @click="runPreview"
          >
            {{ t('accountingExport.actions.preview') }}
          </UButton>
          <UButton
            icon="i-lucide-download"
            block
            class="sm:w-auto"
            :loading="downloading"
            :disabled="!preview"
            @click="download"
          >
            {{ t('accountingExport.actions.download') }}
          </UButton>
        </div>
      </div>
    </UCard>

    <section
      v-if="preview"
      class="space-y-4"
    >
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
        <UCard :ui="{ body: 'p-2' }">
          <div class="text-h2 tnum">
            {{ preview.invoice_count }}
          </div>
          <div class="text-caption text-subtle">
            {{ t('accountingExport.counters.invoices') }}
          </div>
        </UCard>
        <UCard :ui="{ body: 'p-2' }">
          <div class="text-h2 tnum">
            {{ preview.payment_count }}
          </div>
          <div class="text-caption text-subtle">
            {{ t('accountingExport.counters.payments') }}
          </div>
        </UCard>
        <UCard :ui="{ body: 'p-2' }">
          <div class="text-h2 tnum">
            {{ preview.total_base }}
          </div>
          <div class="text-caption text-subtle">
            {{ t('accountingExport.counters.base') }}
          </div>
        </UCard>
        <UCard :ui="{ body: 'p-2' }">
          <div class="text-h2 tnum">
            {{ preview.total }}
          </div>
          <div class="text-caption text-subtle">
            {{ t('accountingExport.counters.total') }}
          </div>
        </UCard>
      </div>

      <UCard
        v-if="preview.sample_invoices.length"
        :ui="{ body: 'p-0 overflow-x-auto' }"
      >
        <table class="w-full text-sm">
          <thead>
            <tr class="text-start text-subtle">
              <th
                v-for="c in invoiceCols"
                :key="c"
                class="px-2 py-1 whitespace-nowrap"
              >
                {{ t(`accountingExport.cols.${c}`) }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, i) in preview.sample_invoices"
              :key="i"
              class="border-t"
            >
              <td
                v-for="c in invoiceCols"
                :key="c"
                class="px-2 py-1 whitespace-nowrap"
              >
                {{ row[c] }}
              </td>
            </tr>
          </tbody>
        </table>
      </UCard>
    </section>
  </div>
</template>
