<script setup lang="ts">
import SignatureCanvas from '~~/app/components/shared/SignatureCanvas.vue'
import { parseDateOnly } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'

definePageMeta({ layout: 'public' })
useHead({ meta: [{ name: 'referrer', content: 'no-referrer' }] })

const { t, locale, loadLocaleMessages } = useI18n()
const config = useRuntimeConfig()
const endpoint = `${config.public.apiBaseUrl}/api/v1/budget/public/tablet-sign/current`

interface PublicTabletSignItem {
  treatment_name: string
  tooth_number: number | null
  quantity: number
  unit_price: string | number
  line_total: string | number
  net_line_total: string | number
  is_recurring: boolean
}

interface PublicTabletSignBudget {
  clinic_name: string
  clinic_logo: string | null
  clinic_currency: string
  patient_name: string
  budget_number: string
  version: number
  valid_until: string | null
  items: PublicTabletSignItem[]
  subtotal: string | number
  total_discount: string | number
  total_tax: string | number
  total: string | number
  has_installments: boolean
  signer_name: string
  relationship_to_patient: 'patient' | 'guardian' | 'representative'
  locale: string
}

const token = ref('')
const budget = ref<PublicTabletSignBudget | null>(null)
const signature = ref<string | null>(null)
const canvas = ref<InstanceType<typeof SignatureCanvas> | null>(null)

const loading = ref(true)
const busy = ref(false)
const linkError = ref(false)
const submitFailed = ref(false)
const done = ref(false)

let loadGeneration = 0

// In memory only, like /p/consent and /p/budget: setLocale would persist the
// cookie and overwrite the tablet's own language (#235).
async function applyLinkLanguage(lang?: string) {
  if (!lang || lang === locale.value) return
  try {
    await loadLocaleMessages(lang as never)
    locale.value = lang as never
  } catch {
    // keep current locale
  }
}

async function loadBudget() {
  const generation = ++loadGeneration
  token.value = window.location.hash.slice(1)
  budget.value = null
  signature.value = null
  loading.value = true
  linkError.value = false
  submitFailed.value = false
  done.value = false

  if (!token.value) {
    loading.value = false
    linkError.value = true
    return
  }

  try {
    const result = await $fetch<{ data: PublicTabletSignBudget }>(endpoint, {
      credentials: 'omit',
      headers: { Authorization: `Bearer ${token.value}` }
    })
    if (generation !== loadGeneration) return
    await applyLinkLanguage(result.data?.locale)
    if (generation !== loadGeneration) return
    budget.value = result.data
  } catch {
    if (generation === loadGeneration) linkError.value = true
  } finally {
    if (generation === loadGeneration) loading.value = false
  }
}

function onHashChange() {
  if (window.location.hash.slice(1) !== token.value) {
    void loadBudget()
  }
}

onMounted(() => {
  window.addEventListener('hashchange', onHashChange)
  void loadBudget()
})

onUnmounted(() => {
  loadGeneration++
  window.removeEventListener('hashchange', onHashChange)
})

function formatMoney(amount: number | string | null | undefined, currency?: string | null): string {
  const n = typeof amount === 'string' ? Number(amount) : (amount ?? 0)
  const cur = currency || 'EUR'
  try {
    return new Intl.NumberFormat(intlLocale(locale.value), {
      style: 'currency',
      currency: cur
    }).format(n)
  } catch {
    return `${n.toFixed(2)} ${cur}`
  }
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  try {
    return parseDateOnly(iso).toLocaleDateString(intlLocale(locale.value), {
      day: '2-digit',
      month: 'long',
      year: 'numeric'
    })
  } catch {
    return iso
  }
}

const relationshipLabel = computed(() => {
  const rel = budget.value?.relationship_to_patient
  if (!rel) return ''
  return t(`budget.tabletSign.relation.${rel}`)
})

async function submit() {
  if (!signature.value || !budget.value || busy.value) return
  const generation = loadGeneration
  busy.value = true
  submitFailed.value = false
  try {
    await $fetch(`${endpoint}/sign`, {
      method: 'POST',
      credentials: 'omit',
      headers: { Authorization: `Bearer ${token.value}` },
      body: { signature: signature.value }
    })
    if (generation === loadGeneration) {
      done.value = true
      budget.value = null
      signature.value = null
    }
  } catch (e: unknown) {
    if (generation !== loadGeneration) return
    const status = (e as { statusCode?: number }).statusCode
    // Only 404/409 mean the link is spent or budget can no longer be signed;
    // any other error preserves the drawn signature so the patient can retry (#1042).
    if (status === 404 || status === 409) {
      linkError.value = true
      budget.value = null
    } else {
      submitFailed.value = true
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="tablet-sign-page mx-auto max-w-3xl px-4 py-6 sm:px-8 sm:py-8">
    <!-- Done / Thank you state (no links back to DentalPin) -->
    <section
      v-if="done"
      role="status"
      class="tablet-status-card tablet-status-done"
      data-testid="tablet-sign-done"
    >
      <div class="tablet-status-icon tablet-status-icon-success">
        <UIcon
          name="i-lucide-circle-check"
          class="size-12"
        />
      </div>
      <h1 class="tablet-status-title">
        {{ t('budget.tabletSign.public.doneTitle') }}
      </h1>
      <p class="tablet-status-body">
        {{ t('budget.tabletSign.public.doneBody') }}
      </p>
    </section>

    <!-- Expired / used / invalid link error state (no links back to DentalPin) -->
    <section
      v-else-if="linkError"
      role="alert"
      class="tablet-status-card tablet-status-error"
      data-testid="tablet-sign-link-error"
    >
      <div class="tablet-status-icon tablet-status-icon-warning">
        <UIcon
          name="i-lucide-clock-alert"
          class="size-12"
        />
      </div>
      <h1 class="tablet-status-title">
        {{ t('budget.tabletSign.public.linkErrorTitle') }}
      </h1>
      <p class="tablet-status-body">
        {{ t('budget.tabletSign.public.linkErrorBody') }}
      </p>
    </section>

    <!-- Loading state -->
    <section
      v-else-if="loading"
      role="status"
      class="space-y-4 py-6"
      data-testid="tablet-sign-loading"
    >
      <USkeleton class="h-12 w-2/3" />
      <USkeleton class="h-6 w-1/2" />
      <USkeleton class="h-64 w-full" />
      <p class="text-center text-base text-[#516875]">
        {{ t('budget.tabletSign.public.loading') }}
      </p>
    </section>

    <!-- Budget review + signature capture -->
    <article
      v-else-if="budget"
      class="space-y-6"
      data-testid="tablet-sign-content"
    >
      <!-- Clinic & Budget header -->
      <header class="tablet-header">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div class="min-w-0">
            <img
              v-if="budget.clinic_logo"
              :src="budget.clinic_logo"
              alt=""
              class="tablet-logo"
            >
            <p
              v-else
              class="tablet-clinic"
            >
              {{ budget.clinic_name }}
            </p>
            <p class="tablet-kicker">
              {{ t('budget.tabletSign.public.kicker') }}
            </p>
            <h1 class="tablet-title">
              {{ budget.budget_number }}
              <span
                v-if="budget.version > 1"
                class="tablet-version"
              >v{{ budget.version }}</span>
            </h1>
          </div>

          <div
            v-if="budget.valid_until"
            class="tablet-validity"
            data-testid="tablet-sign-valid-until"
          >
            <UIcon
              name="i-lucide-calendar-clock"
              class="size-5 shrink-0"
            />
            <span>{{ t('budget.tabletSign.public.validUntil', { date: formatDate(budget.valid_until) }) }}</span>
          </div>
        </div>
      </header>

      <!-- Patient & signer info strip -->
      <dl
        class="tablet-strip"
        data-testid="tablet-sign-strip"
      >
        <div>
          <dt>{{ t('budget.tabletSign.public.patientLabel') }}</dt>
          <dd>{{ budget.patient_name }}</dd>
        </div>
        <div>
          <dt>{{ t('budget.tabletSign.public.signerLabel') }}</dt>
          <dd data-testid="tablet-sign-signer-identity">
            {{ t('budget.tabletSign.public.signerIdentity', { name: budget.signer_name, relation: relationshipLabel }) }}
          </dd>
        </div>
      </dl>

      <!-- Treatment items -->
      <section class="tablet-card">
        <div class="tablet-card-header">
          <h2 class="tablet-section-title">
            {{ t('budget.tabletSign.public.treatmentsTitle') }}
          </h2>
          <span class="tablet-count">
            {{ budget.items.length }}
          </span>
        </div>

        <ul
          class="tablet-items-list"
          data-testid="tablet-sign-items"
        >
          <li
            v-for="(item, idx) in budget.items"
            :key="idx"
            class="tablet-item-row"
          >
            <span class="tablet-item-index">{{ idx + 1 }}</span>
            <div class="min-w-0 flex-1">
              <p class="tablet-item-name">
                {{ item.treatment_name }}
              </p>
              <div class="tablet-item-meta">
                <span v-if="item.tooth_number">
                  {{ t('budget.tabletSign.public.tooth', { number: item.tooth_number }) }}
                </span>
                <span
                  v-if="item.is_recurring"
                  class="tablet-installment-pill"
                  data-testid="tablet-sign-installment-pill"
                >
                  {{ t('budget.tabletSign.public.installmentBadge', { count: item.quantity, amount: formatMoney(item.unit_price, budget.clinic_currency) }) }}
                </span>
              </div>
            </div>
            <div class="tablet-item-money">
              <p
                v-if="!item.is_recurring"
                class="tablet-item-qty"
              >
                {{ item.quantity }} × {{ formatMoney(item.unit_price, budget.clinic_currency) }}
              </p>
              <p class="tablet-item-total">
                <s
                  v-if="Number(item.net_line_total) < Number(item.line_total)"
                  class="tablet-item-gross"
                >{{ formatMoney(item.line_total, budget.clinic_currency) }}</s>
                {{ formatMoney(item.net_line_total, budget.clinic_currency) }}
              </p>
            </div>
          </li>
        </ul>
      </section>

      <!-- Installment payment info (when budget has recurring lines) -->
      <div
        v-if="budget.has_installments"
        class="tablet-payment-note"
        data-testid="tablet-sign-payment-plan"
      >
        <UIcon
          name="i-lucide-calendar-range"
          class="size-5 shrink-0 text-[#126d77]"
        />
        <p>{{ t('budget.tabletSign.public.installmentsNote') }}</p>
      </div>

      <!-- Totals summary -->
      <section class="tablet-totals-card">
        <dl class="tablet-totals">
          <div class="tablet-totals-row">
            <dt>{{ t('budget.tabletSign.public.subtotal') }}</dt>
            <dd>{{ formatMoney(budget.subtotal, budget.clinic_currency) }}</dd>
          </div>
          <div
            v-if="Number(budget.total_discount) > 0"
            class="tablet-totals-row tablet-totals-discount"
          >
            <dt>{{ t('budget.tabletSign.public.discount') }}</dt>
            <dd>−{{ formatMoney(budget.total_discount, budget.clinic_currency) }}</dd>
          </div>
          <div
            v-if="Number(budget.total_tax) > 0"
            class="tablet-totals-row"
          >
            <dt>{{ t('budget.tabletSign.public.tax') }}</dt>
            <dd>{{ formatMoney(budget.total_tax, budget.clinic_currency) }}</dd>
          </div>
          <div class="tablet-totals-row tablet-totals-grand">
            <dt>{{ t('budget.tabletSign.public.total') }}</dt>
            <dd data-testid="tablet-sign-total">
              {{ formatMoney(budget.total, budget.clinic_currency) }}
            </dd>
          </div>
        </dl>
      </section>

      <!-- Signature block -->
      <section class="tablet-sign-block space-y-4">
        <p
          class="tablet-acceptance-text"
          data-testid="tablet-sign-acceptance-text"
        >
          {{ t('budget.tabletSign.public.acceptanceStatement', {
            number: budget.budget_number,
            total: formatMoney(budget.total, budget.clinic_currency)
          }) }}
        </p>

        <p class="tablet-signer-caption">
          {{ t('budget.tabletSign.public.signatureOf', {
            name: budget.signer_name,
            relation: relationshipLabel
          }) }}
        </p>

        <div class="space-y-2">
          <p class="tablet-draw-hint">
            {{ t('budget.tabletSign.public.drawHint') }}
          </p>
          <div class="tablet-canvas-wrap">
            <SignatureCanvas
              ref="canvas"
              v-model="signature"
            />
          </div>
        </div>

        <p
          v-if="submitFailed"
          role="alert"
          class="tablet-submit-error"
          data-testid="tablet-sign-submit-error"
        >
          {{ t('budget.tabletSign.public.submitFailed') }}
        </p>

        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between pt-2">
          <UButton
            variant="outline"
            color="neutral"
            size="xl"
            icon="i-lucide-eraser"
            class="tablet-touch-btn sm:w-auto"
            :disabled="busy"
            data-testid="tablet-sign-clear"
            @click="canvas?.clear()"
          >
            {{ t('budget.tabletSign.public.clear') }}
          </UButton>

          <UButton
            color="primary"
            variant="solid"
            size="xl"
            icon="i-lucide-check"
            class="tablet-touch-btn tablet-confirm-btn sm:min-w-64"
            :loading="busy"
            :disabled="busy || !signature"
            data-testid="tablet-sign-submit"
            @click="submit"
          >
            {{ t('budget.tabletSign.public.acceptAndSign') }}
          </UButton>
        </div>
      </section>
    </article>
  </main>
</template>

<style scoped>
/* Palette aligned with /p/consent (consent_pdf.py) and tablet readability. */
.tablet-sign-page {
  color: #172332;
  font-size: 1.0625rem;
  line-height: 1.5;
}

.tablet-logo {
  max-height: 3.5rem;
  max-width: 70%;
  object-fit: contain;
  margin-bottom: 0.75rem;
}

.tablet-clinic {
  font-size: 1.125rem;
  font-weight: 700;
  color: #126d77;
  margin-bottom: 0.5rem;
}

.tablet-kicker {
  font-size: 0.8125rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #516875;
}

.tablet-title {
  display: inline-block;
  margin-top: 0.25rem;
  padding-bottom: 0.35rem;
  font-size: 1.875rem;
  line-height: 1.2;
  font-weight: 700;
  color: #126d77;
  border-bottom: 3px solid #e8896a;
}

.tablet-version {
  font-size: 1rem;
  font-weight: 500;
  color: #516875;
  margin-inline-start: 0.35rem;
}

.tablet-validity {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.5rem 0.875rem;
  border-radius: 9999px;
  background: #eaf8fa;
  border: 1px solid #cfe2e5;
  color: #126d77;
  font-size: 0.9375rem;
  font-weight: 600;
}

.tablet-strip {
  display: grid;
  grid-template-columns: 1fr;
  gap: 0.75rem 1.5rem;
  padding: 1rem 1.25rem;
  background: #eaf8fa;
  border: 1px solid #cfe2e5;
  border-radius: 0.75rem;
}

@media (min-width: 640px) {
  .tablet-strip {
    grid-template-columns: 1fr 1fr;
  }
}

.tablet-strip dt {
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: #516875;
}

.tablet-strip dd {
  font-size: 1.125rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.tablet-card {
  background: #ffffff;
  border: 1px solid #d7e3e6;
  border-radius: 0.75rem;
  overflow: hidden;
}

.tablet-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.875rem 1.25rem;
  background: #f6fafb;
  border-bottom: 1px solid #d7e3e6;
}

.tablet-section-title {
  font-size: 1.125rem;
  font-weight: 700;
  color: #126d77;
}

.tablet-count {
  font-size: 0.875rem;
  font-weight: 600;
  color: #516875;
}

.tablet-items-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.tablet-item-row {
  display: flex;
  align-items: flex-start;
  gap: 0.875rem;
  padding: 1rem 1.25rem;
  border-bottom: 1px solid #edf3f5;
}

.tablet-item-row:last-child {
  border-bottom: none;
}

.tablet-item-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 2rem;
  height: 2rem;
  border-radius: 9999px;
  background: #eaf8fa;
  color: #126d77;
  font-size: 0.9375rem;
  font-weight: 700;
  flex-shrink: 0;
}

.tablet-item-name {
  font-size: 1.125rem;
  font-weight: 600;
  color: #172332;
}

.tablet-item-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  margin-top: 0.25rem;
  font-size: 0.9375rem;
  color: #516875;
}

.tablet-installment-pill {
  display: inline-block;
  padding: 0.125rem 0.625rem;
  border-radius: 9999px;
  background: #eaf8fa;
  border: 1px solid #b8dce1;
  color: #126d77;
  font-weight: 600;
  font-size: 0.875rem;
}

.tablet-item-money {
  text-align: end;
  flex-shrink: 0;
}

.tablet-item-qty {
  font-size: 0.875rem;
  color: #516875;
}

.tablet-item-total {
  font-size: 1.125rem;
  font-weight: 700;
  color: #172332;
  white-space: nowrap;
}

.tablet-item-gross {
  font-size: 0.9375rem;
  font-weight: 400;
  color: #7c909c;
  margin-inline-end: 0.4rem;
}

.tablet-payment-note {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.875rem 1.25rem;
  border-radius: 0.75rem;
  background: #f0f9fa;
  border: 1px solid #b8dce1;
  color: #172332;
  font-size: 1rem;
  font-weight: 500;
}

.tablet-totals-card {
  padding: 1.25rem;
  border-radius: 0.75rem;
  background: #f6fafb;
  border: 1px solid #cfe2e5;
}

.tablet-totals {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.tablet-totals-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  font-size: 1.0625rem;
}

.tablet-totals-discount {
  color: #15803d;
  font-weight: 600;
}

.tablet-totals-grand {
  margin-top: 0.5rem;
  padding-top: 0.75rem;
  border-top: 2px solid #cfe2e5;
  font-size: 1.5rem;
  font-weight: 800;
  color: #126d77;
}

.tablet-sign-block {
  padding-top: 1.25rem;
  border-top: 2px solid #cfe2e5;
}

.tablet-acceptance-text {
  font-size: 1.1875rem;
  font-weight: 600;
  color: #172332;
}

.tablet-signer-caption {
  font-size: 1rem;
  color: #516875;
  font-weight: 500;
}

.tablet-draw-hint {
  font-size: 0.9375rem;
  color: #516875;
}

.tablet-canvas-wrap :deep(canvas) {
  min-height: 180px;
}

.tablet-submit-error {
  padding: 0.875rem 1rem;
  border-radius: 0.5rem;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
  font-weight: 500;
}

.tablet-touch-btn {
  min-height: 3.25rem;
  font-size: 1.0625rem;
  font-weight: 600;
}

.tablet-confirm-btn {
  background: #126d77;
}

.tablet-status-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 1rem;
  padding: 3rem 1.5rem;
  border-radius: 1rem;
  background: #ffffff;
  border: 1px solid #cfe2e5;
}

.tablet-status-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 5rem;
  height: 5rem;
  border-radius: 9999px;
}

.tablet-status-icon-success {
  background: #dcfce7;
  color: #15803d;
}

.tablet-status-icon-warning {
  background: #fef3c7;
  color: #b45309;
}

.tablet-status-title {
  font-size: 1.75rem;
  font-weight: 700;
  color: #172332;
}

.tablet-status-body {
  max-width: 28rem;
  font-size: 1.1875rem;
  color: #516875;
}
</style>
