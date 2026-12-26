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
interface PublicConsent { title: string, text: string, body_html: string, patient: string, patient_id_document?: string, patient_birth?: string, signer_id_proposal?: string | null, clinic: string, purpose: string, locale?: string, professional?: string | null }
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
  <main class="mx-auto max-w-3xl px-6 py-8 space-y-6">
    <p
      v-if="done"
      role="status"
    >
      {{ t('documents.consent.completed') }}
    </p>
    <p
      v-else-if="error"
      role="alert"
    >
      {{ t('documents.consent.linkError') }}
    </p>
    <template v-else-if="item">
      <header>
        <p>{{ item.clinic }}</p><h1 class="text-2xl font-semibold">
          {{ item.title }}
        </h1><p>{{ item.patient }}</p>
        <p
          v-if="item.patient_id_document"
          data-testid="consent-patient-id"
        >
          {{ item.patient_id_document }}
        </p>
        <p
          v-if="item.patient_birth"
          data-testid="consent-patient-birth"
        >
          {{ t('documents.consent.patientBirth', { date: item.patient_birth }) }}
        </p>
        <p
          v-if="item.professional"
          class="text-sm text-muted-foreground"
        >
          {{ t('documents.consent.practitioner') }}: {{ item.professional }}
        </p>
      </header>
      <p
        v-if="item.purpose === 'revoke'"
        class="font-semibold"
      >
        {{ t('documents.consent.revocationNotice') }}
      </p>
      <!-- eslint-disable vue/no-v-html -- sanitised server-side by render_consent_body, never the raw text -->
      <div
        class="consent-body rounded border p-5"
        data-testid="consent-body"
        v-html="item.body_html"
      />
      <!-- eslint-enable vue/no-v-html -->
      <UFormField
        :label="t('documents.consent.signer')"
        name="signer"
      >
        <UInput
          v-model="signer"
          class="w-full"
          size="lg"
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
          size="lg"
        />
      </UFormField>
      <UFormField
        :label="t('documents.consent.idDocument')"
        :hint="t('documents.consent.idDocumentHint')"
        :required="idRequired"
        name="signerIdDocument"
      >
        <UInput
          v-model="idDocument"
          class="w-full"
          size="lg"
          maxlength="64"
          autocomplete="off"
          autocapitalize="characters"
          spellcheck="false"
          :required="idRequired"
        />
      </UFormField>
      <div>
        <p>{{ t('documents.consent.drawSignature') }}</p><SignatureCanvas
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
      >
        {{ t('documents.consent.submitFailed') }}
      </p>
      <UButton
        :disabled="busy || !signature || !signer.trim() || idMissing"
        size="lg"
        @click="submit"
      >
        {{ t('documents.consent.confirm') }}
      </UButton>
    </template>
    <p v-else>
      {{ t('documents.consent.loading') }}
    </p>
  </main>
</template>

<style scoped>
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
