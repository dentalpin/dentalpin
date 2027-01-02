<script setup lang="ts">
import SignatureCanvas from '~~/app/components/shared/SignatureCanvas.vue'

definePageMeta({ layout: 'public' })
useHead({ meta: [{ name: 'referrer', content: 'no-referrer' }] })
const { t, locale, loadLocaleMessages } = useI18n()
const config = useRuntimeConfig()
const token = ref('')
const endpoint = `${config.public.apiBaseUrl}/api/v1/documents/public/consents/current`
// ``body_html`` is the server-rendered, allowlisted HTML of the consent body (#1171).
// ``text`` is the raw source and is never rendered on this page.
interface PublicConsent { title: string, text: string, body_html: string, patient: string, clinic: string, purpose: string, locale?: string, professional?: string | null, professional_license?: string | null, clinic_logo?: string | null, patient_id_document?: string | null, patient_birth?: string | null, signer_id_proposal?: string | null }
const item = ref<PublicConsent | null>(null)
const signer = ref('')
const relation = ref('patient')
const relationOptions = computed(() => [
  { label: t('documents.consent.patient'), value: 'patient' },
  { label: t('documents.consent.guardian'), value: 'guardian' },
  { label: t('documents.consent.representative'), value: 'representative' }
])
const idDocument = ref('')
// Guardians and representatives must give an ID document; the server enforces it too.
const idRequired = computed(() => relation.value !== 'patient')
const idMissing = computed(() => idRequired.value && !idDocument.value.trim())
const signature = ref<string | null>(null)
const canvas = ref<InstanceType<typeof SignatureCanvas> | null>(null)
// The patient signing themselves gets the ID on record; a guardian or
// representative must give their own, so it is cleared (#1871).
function idProposal(value: string) {
  return value === 'patient' ? item.value?.signer_id_proposal || '' : ''
}
watch(relation, (value) => {
  signer.value = value === 'patient' ? item.value?.patient || '' : ''
  idDocument.value = idProposal(value)
})
const busy = ref(false)
const error = ref(false)
const submitFailed = ref(false)
const done = ref(false)
let loadGeneration = 0
// In memory only, like /p/budget: setLocale would persist the cookie and
// overwrite the tablet's own language for the next visitor (#235).
async function applyLinkLanguage(lang?: string) {
  if (!lang || lang === locale.value) return
  try {
    await loadLocaleMessages(lang as never)
    locale.value = lang as never
  } catch {
    // keep the current locale
  }
}
async function loadConsent() {
  const generation = ++loadGeneration
  token.value = window.location.hash.slice(1)
  item.value = null
  signer.value = ''
  idDocument.value = ''
  relation.value = 'patient'
  signature.value = null
  error.value = false
  submitFailed.value = false
  done.value = false
  if (!token.value) {
    error.value = true
    return
  }
  try {
    const result = await $fetch<{ data: PublicConsent }>(endpoint, { credentials: 'omit', headers: { Authorization: `Bearer ${token.value}` } })
    if (generation !== loadGeneration) return
    await applyLinkLanguage(result.data?.locale)
    if (generation !== loadGeneration) return
    item.value = result.data
    signer.value = result.data?.patient || ''
    idDocument.value = idProposal('patient')
  } catch {
    if (generation === loadGeneration) error.value = true
  }
}
function onHashChange() {
  if (window.location.hash.slice(1) !== token.value) void loadConsent()
}
onMounted(() => {
  window.addEventListener('hashchange', onHashChange)
  void loadConsent()
})
onUnmounted(() => {
  loadGeneration++
  window.removeEventListener('hashchange', onHashChange)
})

async function submit() {
  if (!signature.value || !signer.value.trim() || idMissing.value) return
  const generation = loadGeneration
  busy.value = true
  submitFailed.value = false
  try {
    await $fetch(`${endpoint}/sign`, { method: 'POST', credentials: 'omit', headers: { Authorization: `Bearer ${token.value}` }, body: {
      signer_name: signer.value, relationship_to_patient: relation.value, signer_id_document: idDocument.value.trim() || null, signature: signature.value
    } })
    if (generation === loadGeneration) {
      done.value = true
      item.value = null
    }
  } catch (e: unknown) {
    if (generation !== loadGeneration) return
    // Only these two mean the link is spent; anything else keeps the signature (#1042).
    const status = (e as { statusCode?: number }).statusCode
    if (status === 404 || status === 409) error.value = true
    else submitFailed.value = true
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="consent-page mx-auto max-w-3xl px-4 py-6 sm:px-6 sm:py-10">
    <p
      v-if="done"
      role="status"
      class="consent-notice"
    >
      {{ t('documents.consent.completed') }}
    </p>
    <p
      v-else-if="error"
      role="alert"
      class="consent-notice"
    >
      {{ t('documents.consent.linkError') }}
    </p>
    <article
      v-else-if="item"
      class="space-y-6"
    >
      <header>
        <img
          v-if="item.clinic_logo"
          :src="item.clinic_logo"
          alt=""
          class="consent-logo"
        >
        <p
          v-else
          class="consent-clinic"
        >
          {{ item.clinic }}
        </p>
        <p class="consent-kicker">
          {{ t('documents.consent.kicker') }}
        </p>
        <h1 class="consent-title">
          {{ item.title }}
        </h1>
      </header>
      <dl
        class="consent-strip"
        data-testid="consent-strip"
      >
        <div>
          <dt>{{ t('documents.consent.patient') }}</dt>
          <dd>
            {{ item.patient }}
            <span
              v-if="item.patient_id_document"
              class="consent-license"
              data-testid="consent-patient-id"
            >{{ item.patient_id_document }}</span>
            <span
              v-if="item.patient_birth"
              class="consent-license"
              data-testid="consent-patient-birth"
            >{{ item.patient_birth }}</span>
          </dd>
        </div>
        <div v-if="item.professional">
          <dt>{{ t('documents.consent.practitioner') }}</dt>
          <dd>
            {{ item.professional }}
            <span
              v-if="item.professional_license"
              class="consent-license"
            >{{ t('documents.consent.licenseNumber') }} {{ item.professional_license }}</span>
          </dd>
        </div>
      </dl>
      <p
        v-if="item.purpose === 'revoke'"
        class="consent-notice font-semibold"
      >
        {{ t('documents.consent.revocationNotice') }}
      </p>
      <!-- eslint-disable vue/no-v-html -- sanitised server-side by render_consent_body, never the raw text -->
      <div
        class="consent-body"
        data-testid="consent-body"
        v-html="item.body_html"
      />
      <!-- eslint-enable vue/no-v-html -->
      <section class="consent-sign space-y-4">
        <h2 class="consent-section">
          {{ t('documents.consent.signerSection') }}
        </h2>
        <UFormField
          :label="t('documents.consent.signer')"
          name="signer"
        >
          <UInput
            v-model="signer"
            class="w-full"
            size="xl"
          />
        </UFormField>
        <UFormField
          :label="t('documents.consent.relationship')"
          name="relationship"
        >
          <USelect
            v-model="relation"
            :items="relationOptions"
            class="w-full"
            size="xl"
          />
        </UFormField>
        <UFormField
          :label="t('documents.consent.idDocument')"
          :description="t('documents.consent.idDocumentHint')"
          :required="idRequired"
          name="signerIdDocument"
        >
          <UInput
            v-model="idDocument"
            class="w-full"
            size="xl"
            maxlength="64"
            autocomplete="off"
            autocapitalize="characters"
            spellcheck="false"
            :required="idRequired"
          />
        </UFormField>
        <h2 class="consent-section pt-2">
          {{ t('documents.consent.signSection') }}
        </h2>
        <div>
          <p class="consent-hint">
            {{ t('documents.consent.drawSignature') }}
          </p>
          <SignatureCanvas
            ref="canvas"
            v-model="signature"
          />
          <UButton
            variant="ghost"
            @click="canvas?.clear()"
          >
            {{ t('documents.consent.clear') }}
          </UButton>
        </div>
        <p
          v-if="submitFailed"
          role="alert"
          class="consent-notice"
        >
          {{ t('documents.consent.submitFailed') }}
        </p>
        <UButton
          :disabled="busy || !signature || !signer.trim() || idMissing"
          size="xl"
          block
          class="consent-confirm"
          @click="submit"
        >
          {{ t('documents.consent.confirm') }}
        </UButton>
      </section>
    </article>
    <p
      v-else
      class="consent-notice"
    >
      {{ t('documents.consent.loading') }}
    </p>
  </main>
</template>

<style scoped>
/* Palette shared with the signed PDF (consent_pdf.py); always renders on a
   light paper surface so dark-mode tablets keep full text contrast. */
.consent-page {
  color: #172332;
  background: #ffffff;
  color-scheme: light;
  --ui-bg: #ffffff;
  --ui-bg-elevated: #f8fafc;
  --ui-bg-muted: #f1f5f9;
  --ui-text: #172332;
  --ui-text-highlighted: #172332;
  --ui-text-toned: #334155;
  --ui-text-muted: #516875;
  --ui-border: #cfe2e5;
  --ui-border-accented: #b6d2d7;
}
.consent-logo { max-height: 3.5rem; max-width: 70%; object-fit: contain; margin-bottom: 1rem; }
.consent-clinic { font-size: 1rem; font-weight: 600; color: #126d77; margin-bottom: 1rem; }
.consent-kicker { font-size: 0.8125rem; letter-spacing: 0.08em; text-transform: uppercase; color: #516875; }
.consent-title {
  display: inline-block;
  margin-top: 0.25rem;
  padding-bottom: 0.4rem;
  font-size: 1.75rem;
  line-height: 1.2;
  font-weight: 700;
  color: #126d77;
  border-bottom: 3px solid #e8896a;
}
.consent-strip {
  display: grid;
  grid-template-columns: 1fr;
  gap: 0.75rem 1.5rem;
  padding: 0.875rem 1rem;
  background: #eaf8fa;
  border: 1px solid #cfe2e5;
  border-radius: 0.5rem;
}
@media (min-width: 640px) { .consent-strip { grid-template-columns: 1fr 1fr; } }
.consent-strip dt { font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.06em; color: #516875; }
.consent-strip dd { font-size: 1.0625rem; font-weight: 600; overflow-wrap: anywhere; }
.consent-license { display: block; font-size: 0.875rem; font-weight: 400; color: #516875; }
.consent-notice { padding: 0.75rem 1rem; border-radius: 0.5rem; background: #eaf8fa; border: 1px solid #cfe2e5; }
.consent-section { font-size: 1.125rem; font-weight: 700; color: #126d77; }
.consent-hint { font-size: 0.9375rem; color: #516875; margin-bottom: 0.5rem; }
.consent-sign { padding-top: 1.25rem; border-top: 1px solid #cfe2e5; }
.consent-confirm { background: #126d77; color: #ffffff; }
/* Text stays comfortable to read on a tablet held at arm's length. */
.consent-body {
  font-size: 1.125rem;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.consent-body :deep(p),
.consent-body :deep(ul),
.consent-body :deep(ol) {
  margin-bottom: 0.75rem;
}
.consent-body :deep(h2),
.consent-body :deep(h3),
.consent-body :deep(h4) {
  font-weight: 600;
  line-height: 1.3;
  margin: 1.25rem 0 0.5rem;
}
.consent-body :deep(h2) { font-size: 1.5rem; }
.consent-body :deep(h3) { font-size: 1.25rem; }
.consent-body :deep(h4) { font-size: 1.125rem; }
.consent-body :deep(h2),
.consent-body :deep(h3),
.consent-body :deep(h4) { color: #126d77; }
.consent-body :deep(ul) { list-style: disc; }
.consent-body :deep(ol) { list-style: decimal; }
.consent-body :deep(ul),
.consent-body :deep(ol) { padding-inline-start: 1.5rem; }
.consent-body :deep(li) { margin-bottom: 0.25rem; }
.consent-body :deep(strong) { font-weight: 700; }
.consent-body :deep(em) { font-style: italic; }
.consent-body :deep(> :first-child) { margin-top: 0; }
.consent-body :deep(> :last-child) { margin-bottom: 0; }
</style>
