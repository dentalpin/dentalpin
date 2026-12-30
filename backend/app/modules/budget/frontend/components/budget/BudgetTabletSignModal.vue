<script setup lang="ts">
import type { DeepReadonly } from 'vue'
import type { ApiResponse, BudgetDetail, RelationshipToPatient } from '~~/app/types'
import type { TabletSignLinkResponse } from '../../composables/useBudgets'
import { errorMessage } from '~~/app/utils/error'

const props = defineProps<{
  budget: DeepReadonly<BudgetDetail>
}>()

const emit = defineEmits<{
  signed: []
}>()

const open = defineModel<boolean>('open', { required: true })

const { t, locale } = useI18n()
const api = useApi()
const toast = useToast()
const { createTabletSignLink } = useBudgets()

const loading = ref(false)
const link = ref<TabletSignLinkResponse | null>(null)
const formError = ref<string | null>(null)

const relationship = ref<RelationshipToPatient>('patient')
const signerName = ref('')
const signerIdDocument = ref('')

// Same minor check used by patient_intake/RequestIntakeButton.vue (CR3).
const isMinor = computed(() => {
  const dob = props.budget.patient?.date_of_birth
  if (!dob) return false
  const birth = new Date(dob)
  if (Number.isNaN(birth.getTime())) return false
  const now = new Date()
  let years = now.getFullYear() - birth.getFullYear()
  if (
    now.getMonth() < birth.getMonth()
    || (now.getMonth() === birth.getMonth() && now.getDate() < birth.getDate())
  ) {
    years--
  }
  return years < 18
})

const patientFullName = computed(() => {
  const p = props.budget.patient
  if (!p) return ''
  return `${p.first_name} ${p.last_name}`.trim()
})

const relationshipOptions = computed(() => [
  { label: t('budget.tabletSign.relation.patient'), value: 'patient' },
  { label: t('budget.tabletSign.relation.guardian'), value: 'guardian' },
  { label: t('budget.tabletSign.relation.representative'), value: 'representative' }
])

const idRequired = computed(() => relationship.value !== 'patient')

const canCreate = computed(() => {
  if (loading.value) return false
  if (!signerName.value.trim()) return false
  if (idRequired.value && !signerIdDocument.value.trim()) return false
  return true
})

const expiresAtLabel = computed(() => {
  if (!link.value) return ''
  return new Date(link.value.expires_at).toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit'
  })
})

let pollTimer: ReturnType<typeof setInterval> | null = null

function stopPolling() {
  if (pollTimer) clearInterval(pollTimer)
  pollTimer = null
}

// Poll every 5 s while the link is valid, paused when the tab is hidden (CR3 pattern).
function startPolling(expiresAt: string) {
  stopPolling()
  const until = new Date(expiresAt).getTime() + 60_000
  const budgetId = props.budget.id
  pollTimer = setInterval(async () => {
    if (Date.now() > until) return stopPolling()
    if (typeof document !== 'undefined' && document.hidden) return
    try {
      const res = await api.get<ApiResponse<BudgetDetail>>(
        `/api/v1/budget/budgets/${budgetId}`,
        { errorToast: false }
      )
      if (res.data?.status === 'accepted') {
        stopPolling()
        link.value = null
        open.value = false
        emit('signed')
        toast.add({
          title: t('budget.tabletSign.signedToastTitle'),
          description: t('budget.tabletSign.signedToastBody'),
          color: 'success'
        })
      }
    } catch {
      // Transient polling errors are ignored until the next tick.
    }
  }, 5000)
}

async function prepareForm() {
  if (link.value && new Date(link.value.expires_at).getTime() < Date.now()) {
    link.value = null
  }
  if (link.value) return

  formError.value = null
  if (isMinor.value) {
    relationship.value = 'guardian'
    signerName.value = ''
    signerIdDocument.value = ''
    // Best-effort prefill when patients_clinical is installed; no hard module dependency.
    const patientId = props.budget.patient?.id
    if (patientId) {
      try {
        const guardian = (
          await api.get<{ data: { name: string, relationship: string, dni: string | null } }>(
            `/api/v1/patients_clinical/patients/${patientId}/legal-guardian`,
            { errorToast: false }
          )
        ).data
        if (relationship.value === 'guardian' && !signerName.value) {
          signerName.value = guardian.name || ''
          signerIdDocument.value = guardian.dni || ''
        }
      } catch {
        // Optional endpoint — reception types guardian details manually.
      }
    }
  } else {
    relationship.value = 'patient'
    signerName.value = patientFullName.value
    signerIdDocument.value = ''
  }
}

watch(open, (isOpen) => {
  if (isOpen) void prepareForm()
})

watch(relationship, (value) => {
  if (!open.value || link.value) return
  if (value === 'patient') {
    signerName.value = patientFullName.value
    signerIdDocument.value = ''
  } else if (signerName.value === patientFullName.value) {
    signerName.value = ''
  }
})

watch(() => props.budget.id, () => {
  stopPolling()
  link.value = null
  formError.value = null
})

onBeforeUnmount(() => {
  stopPolling()
})

async function handleCreateLink() {
  if (!canCreate.value) return
  loading.value = true
  formError.value = null
  try {
    const created = await createTabletSignLink(props.budget.id, {
      relationship_to_patient: relationship.value,
      signer_name: signerName.value.trim(),
      signer_id_document: signerIdDocument.value.trim() || null,
      locale: locale.value
    })
    link.value = created
    startPolling(created.expires_at)
  } catch (e) {
    formError.value = errorMessage(e, t('budget.tabletSign.createError'))
  } finally {
    loading.value = false
  }
}

function openOnThisTablet() {
  if (!link.value) return
  window.location.assign(link.value.url)
}

async function copyLink() {
  if (!link.value) return
  try {
    await navigator.clipboard.writeText(link.value.url)
    toast.add({
      title: t('budget.tabletSign.copied'),
      color: 'success'
    })
  } catch {
    // URL remains selectable in the read-only input.
  }
}

function resetToForm() {
  stopPolling()
  link.value = null
  void prepareForm()
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="t('budget.tabletSign.modalTitle')"
    :description="t('budget.tabletSign.modalDescription')"
  >
    <template #body>
      <!-- Generated link state -->
      <div
        v-if="link"
        class="space-y-4 text-center"
        data-testid="tablet-sign-link-ready"
      >
        <UButton
          color="primary"
          variant="solid"
          size="xl"
          block
          icon="i-lucide-tablet-smartphone"
          data-testid="open-on-this-tablet"
          @click="openOnThisTablet"
        >
          {{ t('budget.tabletSign.openOnThisTablet') }}
        </UButton>

        <div class="pt-1">
          <img
            :src="link.qr_data_url"
            alt=""
            class="mx-auto size-52 rounded-lg border border-default bg-white p-2"
            data-testid="tablet-sign-qr"
          >
        </div>

        <p
          class="text-sm font-medium"
          data-testid="tablet-sign-expiry"
        >
          {{ t('budget.tabletSign.validUntilTime', { time: expiresAtLabel }) }}
        </p>

        <p class="text-xs text-muted">
          {{ t('budget.tabletSign.waitingForSignature') }}
        </p>

        <div class="flex items-center gap-2">
          <UInput
            :model-value="link.url"
            readonly
            class="w-full"
            data-testid="tablet-sign-url"
          />
          <UButton
            variant="outline"
            icon="i-lucide-copy"
            data-testid="copy-tablet-sign-link"
            @click="copyLink"
          >
            {{ t('budget.tabletSign.copyLink') }}
          </UButton>
        </div>

        <div class="pt-1">
          <UButton
            variant="ghost"
            color="neutral"
            size="sm"
            @click="resetToForm"
          >
            {{ t('budget.tabletSign.generateAnother') }}
          </UButton>
        </div>
      </div>

      <!-- Signer selection form -->
      <div
        v-else
        class="space-y-4"
        data-testid="tablet-sign-form"
      >
        <UAlert
          v-if="isMinor"
          color="warning"
          variant="subtle"
          icon="i-lucide-shield-alert"
          data-testid="tablet-sign-minor-notice"
          :title="t('budget.tabletSign.minorTitle')"
          :description="t('budget.tabletSign.minorHint')"
        />

        <UAlert
          v-if="formError"
          color="error"
          variant="subtle"
          icon="i-lucide-alert-circle"
          :description="formError"
        />

        <UFormField
          :label="t('budget.tabletSign.whoSigns')"
          required
        >
          <USelect
            v-model="relationship"
            :items="relationshipOptions"
            class="w-full"
            data-testid="tablet-sign-relationship"
          />
        </UFormField>

        <UFormField
          :label="t('budget.tabletSign.signerName')"
          required
        >
          <UInput
            v-model="signerName"
            class="w-full"
            :placeholder="t('budget.tabletSign.signerNamePlaceholder')"
            data-testid="tablet-sign-signer-name"
          />
        </UFormField>

        <UFormField
          :label="t('budget.tabletSign.signerIdDocument')"
          :description="idRequired ? t('budget.tabletSign.signerIdRequiredHint') : t('budget.tabletSign.signerIdOptionalHint')"
          :required="idRequired"
        >
          <UInput
            v-model="signerIdDocument"
            class="w-full"
            maxlength="32"
            autocomplete="off"
            autocapitalize="characters"
            spellcheck="false"
            :placeholder="t('budget.tabletSign.signerIdPlaceholder')"
            data-testid="tablet-sign-signer-id"
          />
        </UFormField>
      </div>
    </template>

    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton
          color="neutral"
          variant="outline"
          @click="open = false"
        >
          {{ t('common.close') }}
        </UButton>
        <UButton
          v-if="!link"
          color="primary"
          variant="solid"
          icon="i-lucide-link"
          :loading="loading"
          :disabled="!canCreate"
          data-testid="create-tablet-sign-link"
          @click="handleCreateLink"
        >
          {{ t('budget.tabletSign.createLink') }}
        </UButton>
      </div>
    </template>
  </UModal>
</template>
