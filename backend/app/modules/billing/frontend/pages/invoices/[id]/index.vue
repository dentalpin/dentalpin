<script setup lang="ts">
import PdfPreviewModal from '~~/app/components/shared/PdfPreviewModal.vue'
import type {
  DocumentSendMethod,
  MatchingBudgetCandidate,
  OnAccountPaymentCandidate
} from '~~/app/types'
import { INVOICE_STATUS_ROLE } from '~~/app/config/severity'
import { PERMISSIONS } from '~~/app/config/permissions'
import { errorMessage } from '~~/app/utils/error'
import type { EntityChip } from '~~/app/components/shared/EntityStatusChips.vue'
import type { EntityAction } from '~~/app/components/shared/EntityActionBar.vue'
import type { TotalLine } from '~~/app/components/shared/EntityTotalsCard.vue'
import type { InfoItem } from '~~/app/components/shared/EntityInfoCard.vue'
import { parseDateOnly } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'
import { invoiceDaysOverdue, isInvoiceOverdue } from '../../../utils/invoiceOverdue'

const route = useRoute()
const router = useRouter()
const { t, locale } = useI18n()
const showPdf = ref(false)
const toast = useToast()
const { can } = usePermissions()
const { currentClinic } = useClinic()
const {
  currentInvoice,
  isLoading,
  fetchInvoice,
  fetchOnAccountCandidates,
  findMatchingBudgets,
  linkInvoiceToBudget,
  issueInvoice,
  voidInvoice,
  sendInvoice,
  createCreditNote,
  downloadPDF,
  canEdit,
  canIssue,
  canRecordPayment,
  canApplyOnAccount,
  canVoid,
  canCreateCreditNote,
  canSend,
  formatCurrency
} = useInvoices()

// Context object passed to compliance-module slot entries (e.g.
// Verifactu-ES). Billing remains country-agnostic; the slot registry
// resolves which component to render per clinic country.
const complianceSlotCtx = computed(() => ({
  invoice: currentInvoice.value,
  clinic: currentClinic.value
}))

const invoiceId = computed(() => route.params.id as string)
useHead({
  title: () => (currentInvoice.value?.id === invoiceId.value && currentInvoice.value.invoice_number)
    || t('nav.invoices')
})
const comesFromPatient = computed(() => route.query.from === 'patient' && route.query.patientId)
const backLabel = computed(() => comesFromPatient.value ? t('common.back') : t('invoice.title'))

// Modal states
const showPaymentModal = ref(false)
const showApplyOnAccountModal = ref(false)
const showCreditNoteModal = ref(false)
const showSendModal = ref(false)
const showIssueConfirm = ref(false)
const isCheckingIssueBalance = ref(false)
const issueOnAccount = ref<{ available: number, amount: number } | null>(null)
const issueMatchingBudgets = ref<MatchingBudgetCandidate[]>([])
const issueSelectedBudgetId = ref<string | null>(null)
watch(invoiceId, () => {
  showIssueConfirm.value = false
  issueOnAccount.value = null
  issueMatchingBudgets.value = []
  issueSelectedBudgetId.value = null
})
const isProcessing = ref(false)
const isDownloadingPdf = ref(false)
const isSending = ref(false)

// Available on-account payments for manual issued/partial invoices
const onAccountCandidates = ref<OnAccountPaymentCandidate[]>([])
function sumOnAccountCents(candidates: OnAccountPaymentCandidate[]) {
  return candidates.reduce(
    (sum, candidate) => sum + Math.max(0, Math.round(Number(candidate.available || 0) * 100)),
    0
  )
}

const onAccountTotal = computed(() => sumOnAccountCents(onAccountCandidates.value) / 100)

async function refreshInvoiceAndCandidates() {
  const inv = await fetchInvoice(invoiceId.value)
  onAccountCandidates.value = []
  if (inv && canApplyOnAccount(inv)) {
    try {
      onAccountCandidates.value = await fetchOnAccountCandidates(inv.id)
    } catch (e) {
      console.error('Failed to fetch on-account candidates:', e)
    }
  }
}

// Credit note form
const creditNoteForm = ref({
  reason: '',
  items: [] as { invoice_item_id: string, quantity?: number }[]
})

// Manual Send buttons follow the clinic channel config (issue #287).
const {
  documentButtonsForPatient,
  preferredChannel,
  ensureLoaded: ensureChannelsLoaded
} = useClinicNotificationChannels()

// Send form — one option per clinic manual channel, plus "Mark as sent"
// (no message) which is always available.
const sendForm = ref<{ method: DocumentSendMethod, custom_message: string }>({
  method: 'email',
  custom_message: ''
})

function channelDisabledReason(reason?: 'no_email' | 'no_phone' | 'channel_not_manual'): string | undefined {
  if (reason === 'no_email') return t('notifications.channels.noEmail')
  if (reason === 'no_phone') return t('notifications.channels.noPhone')
  return undefined
}

const sendMethodOptions = computed(() => {
  const options = documentButtonsForPatient(currentInvoice.value?.patient ?? null)
    .map(btn => ({
      value: btn.channel as DocumentSendMethod,
      label: btn.channel === 'email' ? t('invoice.send.sendByEmail') : t('invoice.send.sendByWhatsapp'),
      icon: btn.channel === 'email' ? 'i-lucide-mail' : 'i-lucide-message-circle',
      disabled: btn.disabled,
      hint: channelDisabledReason(btn.reason)
    }))
  options.push({
    value: 'manual',
    label: t('invoice.send.markAsSent'),
    icon: 'i-lucide-check',
    disabled: false,
    hint: undefined
  })
  return options
})

const sendButtonLabel = computed(() => {
  if (sendForm.value.method === 'email') return t('invoice.send.sendEmail')
  if (sendForm.value.method === 'whatsapp') return t('invoice.send.sendWhatsapp')
  return t('invoice.send.markAsSent')
})

// Load invoice
onMounted(async () => {
  await refreshInvoiceAndCandidates()
  if (can(PERMISSIONS.notifications.settingsRead)) {
    ensureChannelsLoaded()
  }
})

// Format date
function formatDate(dateStr: string | undefined): string {
  if (!dateStr) return '-'
  return parseDateOnly(dateStr).toLocaleDateString(intlLocale(locale.value))
}

// Days overdue (positive when due_date is past). Only meaningful for
// invoices still chasing payment — drafts/paid/voided, credit notes (#1090)
// and fully credited originals (#1844) return null.
const daysOverdue = computed<number | null>(() => {
  const inv = currentInvoice.value
  if (!inv || !isInvoiceOverdue(inv)) return null
  const diff = invoiceDaysOverdue(inv)
  return diff > 0 ? diff : null
})

const isOverdue = computed<boolean>(() => daysOverdue.value !== null)
const creditedAmount = computed<number>(() => Number(currentInvoice.value?.credited_total ?? 0))

// Check if billing data is incomplete (for drafts, check patient billing info)
const hasBillingDataIncomplete = computed(() => {
  if (!currentInvoice.value) return false
  if (!canEdit(currentInvoice.value)) return false
  // For drafts, billing comes from patient - check patient's billing completeness
  return currentInvoice.value.patient?.has_complete_billing_info === false
})

const mustCompleteBilling = computed(() =>
  hasBillingDataIncomplete.value && currentInvoice.value?.recipient_tax_id_required !== false
)

// AEAT/compliance rejection summary — picks the worst severity across
// all country-keyed compliance entries. Used to surface a critical
// banner when the invoice was rejected.
const complianceRejection = computed<{ message?: string } | null>(() => {
  if (currentInvoice.value?.is_historical) return null
  const cd = currentInvoice.value?.compliance_data
  if (!cd) return null
  for (const country of Object.keys(cd)) {
    const entry = cd[country] as Record<string, unknown> | undefined
    if (!entry) continue
    const severity = entry.severity as string | undefined
    if (severity === 'error') {
      return { message: (entry.error_message as string | undefined) ?? undefined }
    }
  }
  return null
})

// Actions
function goToPatientBilling() {
  const patientId = currentInvoice.value?.patient?.id
  if (patientId) router.push(patientBillingEditPath(patientId, route.fullPath))
}

async function requestIssue() {
  const invoice = currentInvoice.value
  if (invoice?.id !== invoiceId.value || isCheckingIssueBalance.value) return
  if (mustCompleteBilling.value) {
    goToPatientBilling()
    return
  }

  issueOnAccount.value = null
  issueMatchingBudgets.value = []
  issueSelectedBudgetId.value = null
  const totalCents = Math.round(Number(invoice.total) * 100)
  if (invoice.status === 'draft' && !invoice.budget_id && !invoice.credit_note_for_id
    && !invoice.is_historical && totalCents > 0) {
    isCheckingIssueBalance.value = true
    try {
      const itemProbes = (invoice.items ?? []).map(it => ({
        catalog_item_id: it.catalog_item?.id ?? null,
        quantity: it.quantity,
        unit_price: Number(it.unit_price)
      }))
      const [candidates, matching] = await Promise.all([
        fetchOnAccountCandidates(invoice.id),
        findMatchingBudgets(invoice.patient_id, itemProbes)
      ])
      if (invoice.id !== invoiceId.value) return
      const availableCents = sumOnAccountCents(candidates)
      if (availableCents > 0) {
        issueOnAccount.value = {
          available: availableCents / 100,
          amount: Math.min(availableCents, totalCents) / 100
        }
      }
      issueMatchingBudgets.value = matching
      issueSelectedBudgetId.value = matching.length === 1 ? matching[0]!.budget_id : null
    } catch (e: unknown) {
      toast.add({
        title: t('common.error'),
        description: errorMessage(e, t('invoice.errors.issue')),
        color: 'error'
      })
      return
    } finally {
      isCheckingIssueBalance.value = false
    }
  }
  showIssueConfirm.value = true
}

async function handleIssue(applyOnAccount: boolean) {
  if (currentInvoice.value?.id !== invoiceId.value || isProcessing.value) return

  isProcessing.value = true
  try {
    if (issueSelectedBudgetId.value) {
      await linkInvoiceToBudget(invoiceId.value, issueSelectedBudgetId.value, true)
      await issueInvoice(invoiceId.value)
    } else {
      const selection = issueOnAccount.value
      if (selection) {
        await issueInvoice(invoiceId.value, applyOnAccount
          ? { apply_on_account: true, on_account_amount: selection.amount.toFixed(2) }
          : { apply_on_account: false })
      } else {
        await issueInvoice(invoiceId.value)
      }
    }
    toast.add({
      title: t('common.success'),
      description: t('invoice.messages.issued'),
      color: 'success'
    })
    showIssueConfirm.value = false
    await refreshInvoiceAndCandidates()
  } catch (e: unknown) {
    toast.add({
      title: t('common.error'),
      description: errorMessage(e, t('invoice.errors.issue')),
      color: 'error'
    })
  } finally {
    isProcessing.value = false
  }
}

async function handleVoid() {
  if (!currentInvoice.value) return
  if (!confirm(t('invoice.confirmations.void'))) return

  isProcessing.value = true
  try {
    await voidInvoice(invoiceId.value)
    toast.add({
      title: t('common.success'),
      description: t('invoice.messages.voided'),
      color: 'success'
    })
    await fetchInvoice(invoiceId.value)
  } catch (e) {
    toast.add({
      title: t('common.error'),
      description: errorMessage(e, t('invoice.errors.void')),
      color: 'error'
    })
  } finally {
    isProcessing.value = false
  }
}

function openPaymentModal() {
  if (!currentInvoice.value) return
  showPaymentModal.value = true
}

function openApplyOnAccountModal() {
  if (!currentInvoice.value) return
  showApplyOnAccountModal.value = true
}

function switchToApplyOnAccount() {
  showPaymentModal.value = false
  showApplyOnAccountModal.value = true
}

// Voiding a payment was removed from this screen — refunds happen
// in the payments module (POST /api/v1/payments/{id}/refunds).
// Admins refund from /payments.

function openCreditNoteModal() {
  creditNoteForm.value = {
    reason: '',
    items: []
  }
  showCreditNoteModal.value = true
}

async function handleCreateCreditNote() {
  if (!currentInvoice.value) return
  if (!creditNoteForm.value.reason) {
    toast.add({
      title: t('common.error'),
      description: t('invoice.errors.creditNoteReasonRequired'),
      color: 'error'
    })
    return
  }

  isProcessing.value = true
  try {
    const creditNote = await createCreditNote(invoiceId.value, {
      reason: creditNoteForm.value.reason,
      items: creditNoteForm.value.items.length > 0 ? creditNoteForm.value.items : undefined
    })
    toast.add({
      title: t('common.success'),
      description: t('invoice.messages.creditNoteCreated'),
      color: 'success'
    })
    showCreditNoteModal.value = false
    // Navigate to the new credit note
    router.push(`/invoices/${creditNote.id}`)
  } catch (e) {
    toast.add({
      title: t('common.error'),
      description: errorMessage(e, t('invoice.errors.createCreditNote')),
      color: 'error'
    })
  } finally {
    isProcessing.value = false
  }
}

function openSendModal() {
  // Default to the clinic's preferred channel when the patient can
  // receive it; else the first viable channel; else "Mark as sent".
  const enabled = documentButtonsForPatient(currentInvoice.value?.patient ?? null).filter(b => !b.disabled)
  const preferred = enabled.find(b => b.channel === preferredChannel.value) ?? enabled[0]
  sendForm.value = {
    // SMS filtered above, but narrow explicitly: only email/WhatsApp
    // methods reach the invoice send API.
    method: preferred && preferred.channel !== 'sms' ? preferred.channel : 'manual',
    custom_message: ''
  }
  showSendModal.value = true
}

async function handleSend() {
  if (!currentInvoice.value) return

  isSending.value = true
  try {
    await sendInvoice(invoiceId.value, {
      send_method: sendForm.value.method,
      send_email: sendForm.value.method === 'email',
      custom_message: sendForm.value.method === 'email'
        ? (sendForm.value.custom_message || undefined)
        : undefined
    })

    const message = sendForm.value.method === 'email'
      ? t('invoice.messages.sentByEmail')
      : sendForm.value.method === 'whatsapp'
        ? t('invoice.messages.sentByWhatsapp')
        : t('invoice.messages.sentManually')

    toast.add({
      title: t('common.success'),
      description: message,
      color: 'success'
    })
    showSendModal.value = false
  } catch (e) {
    toast.add({
      title: t('common.error'),
      description: errorMessage(e, t('invoice.errors.send')),
      color: 'error'
    })
  } finally {
    isSending.value = false
  }
}

async function handleDownloadPDF() {
  if (!currentInvoice.value) return

  isDownloadingPdf.value = true
  try {
    await downloadPDF(invoiceId.value, locale.value)
  } catch (e) {
    toast.add({
      title: t('common.error'),
      description: errorMessage(e, t('invoice.pdf.downloadError')),
      color: 'error'
    })
  } finally {
    isDownloadingPdf.value = false
  }
}

function goBack() {
  if (comesFromPatient.value) {
    router.push(`/patients/${route.query.patientId}`)
  } else {
    router.push('/invoices')
  }
}

function scrollToCompliancePanel() {
  const el = document.getElementById('invoice-compliance-panel')
  if (el) {
    el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
}

const statusChips = computed<EntityChip[]>(() => {
  const inv = currentInvoice.value
  if (!inv) return []
  const chips: EntityChip[] = [
    {
      key: 'status',
      role: INVOICE_STATUS_ROLE[inv.status] ?? 'neutral',
      label: t(`invoice.status.${inv.status}`)
    }
  ]
  if (inv.is_fully_credited) {
    chips.push({
      key: 'credited',
      role: 'warning',
      label: t('invoice.credited'),
      icon: 'i-lucide-file-minus'
    })
  } else if (creditedAmount.value > 0) {
    chips.push({
      key: 'partiallyCredited',
      role: 'warning',
      label: t('invoice.partiallyCredited', { amount: formatCurrency(creditedAmount.value) }),
      icon: 'i-lucide-file-minus'
    })
  }
  if (inv.is_historical) {
    chips.push({ key: 'historical', role: 'neutral', label: t('invoice.historical') })
  }
  if (daysOverdue.value !== null) {
    chips.push({
      key: 'overdue',
      role: 'danger',
      label: t('invoice.overdueDays', { n: daysOverdue.value }),
      icon: 'i-lucide-alarm-clock'
    })
  }
  return chips
})

const primaryActions = computed<EntityAction[]>(() => {
  const inv = currentInvoice.value
  if (!inv) return []
  const actions: EntityAction[] = []

  if (canRecordPayment(inv) && can(PERMISSIONS.billing.write)) {
    actions.push({
      key: 'recordPayment',
      label: t('invoice.actions.recordPayment'),
      icon: 'i-lucide-credit-card',
      color: 'success',
      onClick: openPaymentModal
    })
  }

  if (canApplyOnAccount(inv) && can(PERMISSIONS.billing.write) && onAccountCandidates.value.length > 0) {
    actions.push({
      key: 'applyOnAccount',
      label: t('invoice.actions.applyOnAccount'),
      icon: 'i-lucide-wallet',
      color: 'primary',
      variant: 'soft',
      onClick: openApplyOnAccountModal
    })
  }

  if (canIssue(inv) && can(PERMISSIONS.billing.write)) {
    actions.push({
      key: 'issue',
      label: mustCompleteBilling.value ? t('invoice.criticalBanner.billingIncomplete.cta') : t('invoice.actions.issue'),
      icon: mustCompleteBilling.value ? 'i-lucide-user-pen' : 'i-lucide-send',
      color: mustCompleteBilling.value ? 'warning' : 'primary',
      loading: isCheckingIssueBalance.value,
      onClick: requestIssue
    })
  }

  if (canSend(inv) && can(PERMISSIONS.billing.write)) {
    actions.push({
      key: 'sendEmail',
      label: t('invoice.send.title'),
      icon: 'i-lucide-send',
      variant: 'soft',
      onClick: openSendModal
    })
  }

  if (canEdit(inv) && can(PERMISSIONS.billing.write)) {
    actions.push({
      key: 'edit',
      label: t('common.edit'),
      icon: 'i-lucide-pencil',
      variant: 'soft',
      onClick: goToEdit
    })
  }

  return actions
})

const overflowActions = computed<EntityAction[]>(() => {
  const inv = currentInvoice.value
  if (!inv) return []
  const actions: EntityAction[] = []

  if (can(PERMISSIONS.billing.read)) {
    actions.push({
      key: 'previewPdf',
      label: t('common.viewPdf'),
      icon: 'i-lucide-file-text',
      onClick: () => { showPdf.value = true }
    })
  }
  if (inv.status !== 'draft' && can(PERMISSIONS.billing.read)) {
    actions.push({
      key: 'downloadPdf',
      label: t('invoice.actions.downloadPdf'),
      icon: 'i-lucide-download',
      loading: isDownloadingPdf.value,
      onClick: handleDownloadPDF
    })
  }

  if (canCreateCreditNote(inv) && can(PERMISSIONS.billing.write)) {
    actions.push({
      key: 'createCreditNote',
      label: t('invoice.actions.createCreditNote'),
      icon: 'i-lucide-file-minus',
      onClick: openCreditNoteModal
    })
  }

  if (canVoid(inv) && can(PERMISSIONS.billing.admin)) {
    actions.push({
      key: 'void',
      label: t('invoice.actions.void'),
      icon: 'i-lucide-ban',
      destructive: true,
      onClick: handleVoid
    })
  }

  return actions
})

const totalsLines = computed<TotalLine[]>(() => {
  const inv = currentInvoice.value
  if (!inv) return []
  const lines: TotalLine[] = [
    { key: 'subtotal', label: t('invoice.subtotal'), value: inv.subtotal }
  ]
  // Negative on a credit note, where it reduces what is credited (#1013).
  const discount = Number(inv.total_discount)
  if (discount) {
    lines.push({
      key: 'discount',
      label: t('invoice.discount'),
      value: Math.abs(discount),
      sign: discount > 0 ? '-' : '+',
      role: 'success'
    })
  }
  if (inv.total_tax > 0) {
    lines.push({
      key: 'tax',
      label: t('invoice.tax'),
      value: inv.total_tax
    })
  }
  lines.push({
    key: 'total',
    label: t('invoice.total'),
    value: inv.total,
    emphasis: 'strong',
    divider: 'above'
  })
  if (!inv.is_historical && inv.status !== 'draft') {
    if (creditedAmount.value > 0) {
      lines.push({
        key: 'credited',
        label: t('invoice.creditedAmount'),
        value: creditedAmount.value,
        sign: '-',
        role: 'warning'
      })
    }
    lines.push({
      key: 'paid',
      label: t('invoice.paid'),
      value: inv.total_paid,
      role: 'success'
    })
    const balanceDue = Number(inv.balance_due)
    if (balanceDue > 0 || creditedAmount.value > 0) {
      lines.push({
        key: 'pending',
        label: t('invoice.balanceDue'),
        value: balanceDue,
        role: balanceDue > 0 ? 'warning' : 'neutral',
        divider: 'above'
      })
    }
  }
  return lines
})

const infoItems = computed<InfoItem[]>(() => {
  const inv = currentInvoice.value
  if (!inv) return []
  const items: InfoItem[] = []
  if (inv.issue_date) {
    items.push({ key: 'issueDate', label: t('invoice.info.issueDate'), value: formatDate(inv.issue_date) })
  }
  if (!inv.is_historical && inv.due_date) {
    items.push({ key: 'dueDate', label: t('invoice.info.dueDate'), value: formatDate(inv.due_date) })
  }
  if (inv.issuer) {
    items.push({
      key: 'issuedBy',
      label: t('invoice.info.issuedBy'),
      value: `${inv.issuer.first_name} ${inv.issuer.last_name}`
    })
  } else if (inv.creator) {
    items.push({
      key: 'createdBy',
      label: t('invoice.info.createdBy'),
      value: `${inv.creator.first_name} ${inv.creator.last_name}`
    })
  }
  if (inv.budget) {
    items.push({
      key: 'budget',
      label: t('invoice.info.budget'),
      link: { to: `/budgets/${inv.budget.id}`, label: inv.budget.budget_number }
    })
  }
  if (inv.credit_note_for) {
    items.push({
      key: 'creditNoteFor',
      label: t('invoice.info.creditNoteFor'),
      link: {
        to: `/invoices/${inv.credit_note_for.id}`,
        label: inv.credit_note_for.invoice_number ?? t('invoice.draftNoNumber')
      }
    })
  }
  return items
})

function goToEdit() {
  router.push(`/invoices/${invoiceId.value}/edit`)
}

function goToBudget() {
  if (currentInvoice.value?.budget_id) {
    router.push(`/budgets/${currentInvoice.value.budget_id}`)
  }
}

function goToCreditNoteFor() {
  if (currentInvoice.value?.credit_note_for_id) {
    router.push(`/invoices/${currentInvoice.value.credit_note_for_id}`)
  }
}
</script>

<template>
  <div class="space-y-6">
    <!-- Loading state. `currentInvoice` is shared state: never render one
         whose id is not the route's. -->
    <div
      v-if="isLoading && currentInvoice?.id !== invoiceId"
      class="space-y-4"
    >
      <USkeleton class="h-8 w-48" />
      <USkeleton class="h-64 w-full" />
    </div>

    <!-- Invoice not found -->
    <div
      v-else-if="currentInvoice?.id !== invoiceId"
      class="text-center py-12"
    >
      <UIcon
        name="i-lucide-file-x"
        class="w-12 h-12 text-subtle mx-auto mb-4"
      />
      <h3 class="text-h2 text-default mb-2">
        {{ t('invoice.notFound') }}
      </h3>
      <UButton @click="goBack">
        {{ backLabel }}
      </UButton>
    </div>

    <!-- Invoice content -->
    <template v-else>
      <!-- Header -->
      <DetailPageHeader
        :title="currentInvoice.invoice_number || t('invoice.draftNoNumber')"
        :back-to="{
          to: comesFromPatient ? `/patients/${route.query.patientId}` : '/invoices',
          label: backLabel
        }"
      >
        <template #status>
          <div class="flex flex-wrap items-center gap-1.5">
            <EntityStatusChips :chips="statusChips" />
            <!--
              Compliance modules surface AEAT/factur-x/etc. badges here.
              Renders nothing when there is no compliance data for the
              active country.
            -->
            <ModuleSlot
              v-if="!currentInvoice.is_historical"
              name="invoice.detail.header.meta"
              :ctx="complianceSlotCtx"
            />
          </div>
        </template>
        <template #subtitle>
          <NuxtLink
            v-if="currentInvoice.patient"
            :to="`/patients/${currentInvoice.patient.id}`"
            class="inline-block text-body text-primary-accent hover:text-primary-700 dark:text-primary-400 dark:hover:text-primary-300 hover:underline"
          >
            {{ currentInvoice.patient.first_name }} {{ currentInvoice.patient.last_name }}
          </NuxtLink>
        </template>
        <template #actions>
          <EntityActionBar
            :primary="primaryActions"
            :overflow="overflowActions"
          />
        </template>
      </DetailPageHeader>
      <PdfPreviewModal
        :id="currentInvoice.id"
        v-model:open="showPdf"
        kind="invoice"
        :draft="currentInvoice.status === 'draft'"
      />

      <!-- Critical banner — AEAT rejection (or future compliance failures).
           The header badge keeps the at-a-glance signal; this banner makes
           the next action ("Corregir y reenviar") impossible to miss. -->
      <EntityCriticalBanner
        v-if="complianceRejection"
        role="danger"
        :title="t('invoice.criticalBanner.aeatRejected.title')"
        :description="complianceRejection.message"
        :cta="{
          label: t('invoice.criticalBanner.aeatRejected.cta'),
          icon: 'i-lucide-pencil',
          onClick: scrollToCompliancePanel
        }"
      />

      <EntityCriticalBanner
        v-if="mustCompleteBilling"
        role="warning"
        :title="t('invoice.criticalBanner.billingIncomplete.title')"
        :description="t('invoice.billingDataIncompleteHint')"
        :cta="{
          label: t('invoice.criticalBanner.billingIncomplete.cta'),
          icon: 'i-lucide-user-pen',
          onClick: goToPatientBilling
        }"
      />

      <!-- Main content grid -->
      <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <!-- Left column - Invoice details -->
        <div class="lg:col-span-2 space-y-6">
          <!-- Invoice info card -->
          <UCard>
            <template #header>
              <h3 class="font-semibold text-default">
                {{ t('invoice.details') }}
              </h3>
            </template>

            <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <dt class="text-caption text-subtle">
                  {{ t('invoice.issueDate') }}
                </dt>
                <dd class="font-medium text-default">
                  {{ formatDate(currentInvoice.issue_date) }}
                </dd>
              </div>
              <div>
                <dt class="text-caption text-subtle">
                  {{ t('invoice.dueDate') }}
                </dt>
                <dd
                  class="font-medium"
                  :class="isOverdue ? 'text-danger-accent' : 'text-default'"
                >
                  {{ formatDate(currentInvoice.due_date) }}
                </dd>
              </div>
              <!-- Billing data incomplete warning -->
              <div
                v-if="hasBillingDataIncomplete && !mustCompleteBilling"
                class="col-span-2 flex items-center gap-2 px-3 py-2 alert-surface-warning rounded-token-md"
              >
                <UIcon
                  name="i-lucide-alert-triangle"
                  class="w-5 h-5 flex-shrink-0"
                />
                <div class="flex-1">
                  <p class="font-medium">
                    {{ t('invoice.noTaxId') }}
                  </p>
                  <p class="text-sm text-warning-accent">
                    {{ t('invoice.noTaxIdHint') }}
                  </p>
                </div>
                <UButton
                  size="sm"
                  variant="outline"
                  color="warning"
                  @click="goToPatientBilling"
                >
                  {{ t('invoice.editPatientBilling') }}
                </UButton>
              </div>

              <div>
                <dt class="text-caption text-subtle">
                  {{ t('invoice.billingName') }}
                </dt>
                <dd class="font-medium text-default">
                  {{ currentInvoice.billing_name || '-' }}
                </dd>
              </div>
              <div v-if="currentInvoice.billing_tax_id">
                <dt class="text-caption text-subtle">
                  {{ t('invoice.taxId') }}
                </dt>
                <dd class="font-medium text-default">
                  {{ currentInvoice.billing_tax_id }}
                </dd>
              </div>
              <div v-if="currentInvoice.budget">
                <dt class="text-caption text-subtle">
                  {{ t('invoice.linkedBudget') }}
                </dt>
                <dd>
                  <UButton
                    variant="link"
                    size="sm"
                    class="p-0"
                    @click="goToBudget"
                  >
                    {{ currentInvoice.budget.budget_number }}
                  </UButton>
                </dd>
              </div>
              <div v-if="currentInvoice.treatment_plan">
                <dt class="text-caption text-subtle">
                  {{ t('invoice.linkedPlan') }}
                </dt>
                <dd>
                  <UButton
                    variant="link"
                    size="sm"
                    class="p-0"
                    :to="`/treatment-plans/${currentInvoice.treatment_plan.id}`"
                  >
                    {{ currentInvoice.treatment_plan.plan_number }}
                  </UButton>
                </dd>
              </div>
              <div v-if="currentInvoice.credit_note_for">
                <dt class="text-caption text-subtle">
                  {{ t('invoice.creditNoteFor') }}
                </dt>
                <dd>
                  <UButton
                    variant="link"
                    size="sm"
                    class="p-0"
                    @click="goToCreditNoteFor"
                  >
                    {{ currentInvoice.credit_note_for.invoice_number || t('invoice.draftNoNumber') }}
                  </UButton>
                </dd>
              </div>
            </div>
          </UCard>

          <!-- Items card -->
          <UCard>
            <template #header>
              <h3 class="font-semibold text-default">
                {{ t('invoice.items') }}
              </h3>
            </template>

            <div class="divide-y divide-[var(--color-border-subtle)]">
              <div
                v-for="item in currentInvoice.items"
                :key="item.id"
                class="py-3 first:pt-0 last:pb-0"
              >
                <div class="flex justify-between items-start gap-4">
                  <div class="flex-1 min-w-0">
                    <div class="flex items-center gap-2 flex-wrap">
                      <span class="font-medium text-default">{{ item.description }}</span>
                      <span
                        v-if="item.tooth_number"
                        class="inline-flex items-center px-1.5 py-0.5 rounded bg-[var(--ui-bg-elevated)] text-caption font-medium text-default"
                      >
                        #{{ item.tooth_number }}
                        <span
                          v-if="item.surfaces?.length"
                          class="ms-1 text-subtle font-normal"
                        >
                          {{ item.surfaces.join(', ') }}
                        </span>
                      </span>
                    </div>
                    <p
                      v-if="item.internal_code"
                      class="text-caption text-subtle mt-1"
                    >
                      {{ item.internal_code }}
                    </p>
                  </div>
                  <div class="text-end">
                    <p class="text-caption text-subtle">
                      {{ item.quantity }} x {{ formatCurrency(item.unit_price) }}
                    </p>
                    <p
                      v-if="Number(item.line_discount)"
                      class="text-sm text-success-accent"
                    >
                      {{ formatCurrency(-Number(item.line_discount)) }}
                    </p>
                    <p class="font-semibold text-default">
                      {{ formatCurrency(item.line_total) }}
                    </p>
                    <p class="text-xs text-subtle">
                      {{ t('invoice.vat') }} {{ item.vat_rate }}%
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </UCard>

          <!-- Payments card. The link rows live in billing's
               ``invoice_payments`` table; the underlying Payment is in
               the payments module. Refunds happen via
               /api/v1/payments/{id}/refunds — not from this screen. -->
          <UCard v-if="!currentInvoice.is_historical && currentInvoice.invoice_payments?.length">
            <template #header>
              <h3 class="font-semibold text-default">
                {{ t('invoice.payments.title') }}
              </h3>
            </template>

            <div class="divide-y divide-[var(--color-border-subtle)]">
              <div
                v-for="ip in currentInvoice.invoice_payments"
                :key="ip.id"
                class="py-3 first:pt-0 last:pb-0 flex items-center justify-between"
              >
                <div>
                  <p class="font-medium text-default">
                    {{ formatCurrency(ip.imputed_amount ?? ip.amount) }}
                  </p>
                  <p class="text-caption text-subtle">
                    {{ formatDate(ip.created_at) }}
                  </p>
                </div>
              </div>
            </div>
          </UCard>
        </div>

        <!-- Right column - Summary.
             Order on desktop (lg ≥1024px) is the document order:
             Totals → Info → Notes → Compliance.
             On mobile the most operative question is "is it paid?",
             so we want the compliance / totals block at the top — the
             outer grid already places the sidebar below main on mobile,
             but inside the sidebar we keep "money first". -->
        <div class="space-y-6">
          <EntityTotalsCard
            :title="t('invoice.summary')"
            :lines="totalsLines"
          />

          <div
            v-if="canApplyOnAccount(currentInvoice) && onAccountTotal > 0"
            class="flex items-start gap-2.5 rounded-token-md border border-info-accent/30 bg-info-50 px-3 py-2.5 text-sm text-info-900 dark:bg-info-950 dark:text-info-100"
          >
            <UIcon
              name="i-lucide-wallet"
              class="mt-0.5 h-4 w-4 shrink-0 text-info-accent"
            />
            <div class="flex-1 space-y-1.5">
              <p class="font-medium">
                {{ t('invoice.onAccount.patientBalanceHint', { amount: formatCurrency(onAccountTotal) }) }}
              </p>
              <UButton
                v-if="can(PERMISSIONS.billing.write)"
                size="xs"
                color="primary"
                variant="soft"
                @click="openApplyOnAccountModal"
              >
                {{ t('invoice.actions.applyOnAccount') }}
              </UButton>
            </div>
          </div>

          <EntityInfoCard
            v-if="infoItems.length"
            :items="infoItems"
          />

          <!-- Notes card -->
          <UCard v-if="currentInvoice.public_notes || currentInvoice.internal_notes">
            <template #header>
              <h3 class="font-semibold text-default">
                {{ t('invoice.notes') }}
              </h3>
            </template>

            <div class="space-y-4">
              <div v-if="currentInvoice.public_notes">
                <dt class="text-caption text-subtle mb-1">
                  {{ t('invoice.publicNotes') }}
                </dt>
                <dd class="text-default whitespace-pre-wrap">
                  {{ currentInvoice.public_notes }}
                </dd>
              </div>
              <div v-if="currentInvoice.internal_notes">
                <dt class="text-caption text-subtle mb-1">
                  {{ t('invoice.internalNotes') }}
                </dt>
                <dd class="text-default whitespace-pre-wrap">
                  {{ currentInvoice.internal_notes }}
                </dd>
              </div>
            </div>
          </UCard>

          <!--
            Compliance modules (Verifactu-ES, factur-x-FR, ...) plug
            into this slot via `useModuleSlots`. Billing has no compile-
            time dependency on any of them. The anchor id is used by
            the EntityCriticalBanner CTA above to scroll the user
            directly to the correction panel.
          -->
          <div id="invoice-compliance-panel">
            <ModuleSlot
              name="invoice.detail.compliance"
              :ctx="complianceSlotCtx"
            />
          </div>
        </div>
      </div>
    </template>

    <!-- Issue confirmation modal -->
    <UModal
      v-model:open="showIssueConfirm"
      :title="t('invoice.actions.issue')"
      :dismissible="!isProcessing"
    >
      <template #body>
        <div class="p-4">
          <div class="flex items-start gap-3">
            <div class="shrink-0 w-10 h-10 rounded-full alert-surface-warning flex items-center justify-center">
              <UIcon
                name="i-lucide-send"
                class="w-5 h-5"
              />
            </div>
            <div class="flex-1 space-y-2">
              <p class="text-default font-medium">
                {{ t('invoice.confirmations.issue') }}
              </p>
              <p class="text-caption text-subtle">
                {{ t('invoice.confirmations.issueDescription') }}
              </p>
              <div
                v-if="issueMatchingBudgets.length"
                class="rounded-md border border-info-accent/30 bg-info-50 p-3 text-sm text-info-900 dark:bg-info-950 dark:text-info-100 space-y-2"
              >
                <p class="font-medium">
                  {{ issueMatchingBudgets.length === 1
                    ? t('invoice.matchingBudget.questionSingle', { number: issueMatchingBudgets[0]!.budget_number })
                    : t('invoice.matchingBudget.questionMultiple') }}
                </p>
                <div class="space-y-1 text-xs">
                  <label
                    v-for="match in issueMatchingBudgets"
                    :key="match.budget_id"
                    class="flex cursor-pointer items-center gap-2"
                  >
                    <input
                      type="radio"
                      name="issue-matching-budget"
                      :checked="issueSelectedBudgetId === match.budget_id"
                      :disabled="isProcessing"
                      @change="issueSelectedBudgetId = match.budget_id"
                    >
                    <span>
                      <strong>{{ match.budget_number }}</strong>
                      ({{ t(`budget.status.${match.status}`) }} · {{ formatCurrency(match.total) }})
                    </span>
                  </label>
                  <label class="flex cursor-pointer items-center gap-2">
                    <input
                      type="radio"
                      name="issue-matching-budget"
                      :checked="issueSelectedBudgetId === null"
                      :disabled="isProcessing"
                      @change="issueSelectedBudgetId = null"
                    >
                    <span>{{ t('invoice.matchingBudget.keepStandalone') }}</span>
                  </label>
                </div>
              </div>
              <p
                v-if="issueOnAccount && !issueSelectedBudgetId"
                class="text-default font-medium"
              >
                {{ t('invoice.issueOnAccount.prompt', {
                  available: formatCurrency(issueOnAccount.available),
                  amount: formatCurrency(issueOnAccount.amount)
                }) }}
              </p>
              <p
                v-if="hasBillingDataIncomplete && !mustCompleteBilling"
                class="text-caption text-warning-accent font-medium"
              >
                {{ t('invoice.confirmations.issueWithoutTaxId') }}
              </p>
            </div>
          </div>
        </div>
      </template>
      <template #footer>
        <div class="flex flex-wrap justify-end gap-2">
          <UButton
            variant="ghost"
            color="neutral"
            :disabled="isProcessing"
            @click="showIssueConfirm = false"
          >
            {{ t('common.cancel') }}
          </UButton>
          <UButton
            v-if="issueOnAccount && !issueSelectedBudgetId"
            color="neutral"
            variant="outline"
            :disabled="isProcessing"
            @click="handleIssue(false)"
          >
            {{ t('invoice.issueOnAccount.skip') }}
          </UButton>
          <UButton
            color="primary"
            icon="i-lucide-send"
            :loading="isProcessing"
            @click="handleIssue(Boolean(issueOnAccount && !issueSelectedBudgetId))"
          >
            {{ issueSelectedBudgetId
              ? t('invoice.matchingBudget.linkAndIssue')
              : issueOnAccount
                ? t('invoice.issueOnAccount.apply', { amount: formatCurrency(issueOnAccount.amount) })
                : t('invoice.actions.issue') }}
          </UButton>
        </div>
      </template>
    </UModal>

    <!-- Payment Modal — shared CollectAmountModal UX, identical to BudgetCollectModal. -->
    <InvoiceCollectModal
      v-if="currentInvoice?.id === invoiceId"
      v-model:open="showPaymentModal"
      :invoice-id="invoiceId"
      :invoice-number="currentInvoice.invoice_number"
      :patient-name="currentInvoice.patient
        ? `${currentInvoice.patient.first_name} ${currentInvoice.patient.last_name}`
        : undefined"
      :balance-due="currentInvoice.balance_due"
      :total="currentInvoice.total"
      :available-on-account="canApplyOnAccount(currentInvoice) ? onAccountTotal : 0"
      @recorded="refreshInvoiceAndCandidates"
      @apply-on-account="switchToApplyOnAccount"
    />

    <!-- Apply existing on-account payments modal (manual invoices only) -->
    <InvoiceApplyOnAccountModal
      v-if="currentInvoice?.id === invoiceId && canApplyOnAccount(currentInvoice)"
      v-model:open="showApplyOnAccountModal"
      :invoice-id="invoiceId"
      :invoice-number="currentInvoice.invoice_number"
      :patient-name="currentInvoice.patient
        ? `${currentInvoice.patient.first_name} ${currentInvoice.patient.last_name}`
        : undefined"
      :balance-due="currentInvoice.balance_due"
      :candidates="onAccountCandidates"
      @applied="refreshInvoiceAndCandidates"
    />

    <!-- Credit Note Modal -->
    <UModal
      v-model:open="showCreditNoteModal"
      :title="t('invoice.createCreditNote')"
    >
      <template #body>
        <div class="space-y-4 p-4">
          <UFormField :label="t('invoice.creditNoteReason')">
            <UTextarea
              v-model="creditNoteForm.reason"
              :rows="3"
              :placeholder="t('invoice.creditNoteReasonPlaceholder')"
            />
          </UFormField>

          <p class="text-caption text-subtle">
            {{ t('invoice.creditNoteInfo') }}
          </p>
        </div>
      </template>
      <template #footer>
        <div class="flex justify-end gap-2">
          <UButton
            variant="ghost"
            color="neutral"
            @click="showCreditNoteModal = false"
          >
            {{ t('common.cancel') }}
          </UButton>
          <UButton
            color="warning"
            :loading="isProcessing"
            @click="handleCreateCreditNote"
          >
            {{ t('invoice.actions.createCreditNote') }}
          </UButton>
        </div>
      </template>
    </UModal>

    <!-- Send Invoice Modal -->
    <UModal
      v-model:open="showSendModal"
      :title="t('invoice.send.title')"
    >
      <template #body>
        <div class="space-y-4 p-4">
          <p class="text-muted dark:text-subtle">
            {{ t('invoice.send.description') }}
          </p>

          <!-- One option per clinic manual channel + "Mark as sent".
               Channels the patient cannot receive stay visible but
               disabled (issue #287). -->
          <div class="flex flex-wrap gap-2">
            <button
              v-for="opt in sendMethodOptions"
              :key="opt.value"
              type="button"
              class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-token-md text-sm font-medium transition-colors border"
              :class="[
                sendForm.method === opt.value
                  ? 'border-primary bg-primary/10 text-primary-accent'
                  : 'border-default bg-default text-default hover:bg-elevated',
                opt.disabled ? 'opacity-50 cursor-not-allowed' : ''
              ]"
              :disabled="opt.disabled"
              :title="opt.hint"
              :aria-pressed="sendForm.method === opt.value"
              @click="sendForm.method = opt.value"
            >
              <UIcon
                :name="opt.icon"
                class="w-4 h-4"
              />
              {{ opt.label }}
            </button>
          </div>

          <div
            v-if="sendForm.method === 'email'"
            class="space-y-3"
          >
            <p class="text-caption text-subtle">
              {{ t('invoice.send.willSendTo') }}: <strong>{{ currentInvoice?.patient?.email }}</strong>
            </p>

            <UFormField :label="t('invoice.send.customMessage')">
              <UTextarea
                v-model="sendForm.custom_message"
                :placeholder="t('invoice.send.customMessagePlaceholder')"
                :rows="3"
              />
            </UFormField>
          </div>

          <p
            v-else-if="sendForm.method === 'whatsapp'"
            class="text-caption text-subtle"
          >
            {{ t('invoice.send.willSendToPhone') }}: <strong>{{ currentInvoice?.patient?.phone }}</strong>
          </p>

          <p
            v-else
            class="text-caption text-subtle"
          >
            {{ t('invoice.send.manualNote') }}
          </p>
        </div>
      </template>
      <template #footer>
        <div class="flex justify-end gap-2">
          <UButton
            variant="ghost"
            color="neutral"
            @click="showSendModal = false"
          >
            {{ t('common.cancel') }}
          </UButton>
          <UButton
            color="primary"
            :loading="isSending"
            @click="handleSend"
          >
            {{ sendButtonLabel }}
          </UButton>
        </div>
      </template>
    </UModal>
  </div>
</template>
