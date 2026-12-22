<script setup lang="ts">
/**
 * Treasury page: cash/bank accounts with derived balances, transfers
 * between accounts, and per-account statements. Balances are
 * transfer-derived; payment/expense auto-posting is explicitly Later
 * (see module CLAUDE.md).
 */
import type { TreasuryAccount, TreasuryEntry } from '../../composables/useTreasury'
import { PERMISSIONS } from '~~/app/config/permissions'
import { errorDetail } from '~~/app/utils/error'
import { intlLocale } from '~~/app/utils/intlLocale'

definePageMeta({ middleware: ['auth'] })

const { t, locale } = useI18n()
const { can } = usePermissions()
const { listAccounts, createAccount, updateAccount, transfer, statement, correct } = useTreasury()
const { currentClinic } = useClinic()
const toast = useToast()

const canWrite = computed(() => can(PERMISSIONS.treasury.write))

if (!can(PERMISSIONS.treasury.read)) await navigateTo('/')

const accounts = ref<TreasuryAccount[]>([])
const entries = ref<TreasuryEntry[]>([])
const selectedId = ref<string | null>(null)
const isLoading = ref(false)

// The statement loads newest first, one page at a time; "Load more"
// appends older movements (#1483). One extra row is requested to know
// whether an older page exists without a count query.
const STATEMENT_PAGE = 100
const statementOffset = ref(0)
const hasMoreEntries = ref(false)
const loadingMore = ref(false)
// Only the newest statement request may write ``entries`` (account
// switch or reload while a "Load more" is in flight).
let statementSeq = 0

const showAccountModal = ref(false)
const newName = ref('')
const newKind = ref('cash')
const newOpening = ref('')

const showTransferModal = ref(false)
const transferFrom = ref<string | undefined>(undefined)
const transferTo = ref<string | undefined>(undefined)
const transferAmount = ref('')
const transferMemo = ref('')
// In-flight guards: a second click while the POST runs would book the
// transfer / correction twice (the API has no request id).
const transferring = ref(false)
const correcting = ref(false)

const showCorrectModal = ref(false)
const correctAmount = ref('')
const correctDirection = ref<'in' | 'out'>('in')
const correctMemo = ref('')

const selected = computed(() => accounts.value.find(a => a.id === selectedId.value))
const activeAccounts = computed(() => accounts.value.filter(a => a.is_active))

function formatMoney(value: string | number): string {
  const currency = currentClinic.value?.currency || 'EUR'
  try {
    return new Intl.NumberFormat(intlLocale(locale.value), { style: 'currency', currency }).format(Number(value))
  } catch {
    return String(value)
  }
}

function fail(e: unknown) {
  const description = errorDetail(e) ?? String(e)
  toast.add({ title: t('treasury.title'), description, color: 'error' })
}

// Amounts are free text; the API only accepts a plain 1234.50 (#1731).
// Same rule as the expenses CSV import: with both marks the last one is the
// decimal point (1.234,50 and 1,234.50 → 1234.50). With one mark it is a
// thousands separator when it only sits before groups of three digits,
// since money never has three decimals (1.250 and 1,250 → 1250);
// otherwise it is the decimal point (25,50 → 25.50). Anything else is
// sent untouched so the API reports it.
const GROUPED = /^[1-9]\d{0,2}(?:[.,]\d{3})+$/

function normAmount(raw: string): string {
  const value = raw.replace(/\s/g, '')
  if (value.includes(',') && value.includes('.')) {
    const decimal = value.lastIndexOf(',') > value.lastIndexOf('.') ? ',' : '.'
    const thousands = decimal === ',' ? '.' : ','
    return value.split(thousands).join('').replace(decimal, '.')
  }
  const mark = value.includes(',') ? ',' : value.includes('.') ? '.' : null
  if (!mark) return value
  if (GROUPED.test(value.replace(/^[+-]/, ''))) return value.split(mark).join('')
  if (value.split(mark).length === 2) return value.replace(mark, '.')
  return value
}

function formatDate(iso: string): string {
  const tz = currentClinic.value?.timezone
  try {
    return new Intl.DateTimeFormat(intlLocale(locale.value), {
      day: '2-digit',
      month: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      ...(tz ? { timeZone: tz } : {})
    }).format(new Date(iso))
  } catch {
    return new Date(iso).toLocaleString()
  }
}

function isOut(kind: string): boolean {
  return kind.endsWith('_out')
}

async function loadStatement(append = false) {
  const accountId = selectedId.value
  if (!accountId) return
  const seq = ++statementSeq
  const offset = append ? statementOffset.value : 0
  const rows = await statement(accountId, STATEMENT_PAGE + 1, offset)
  if (seq !== statementSeq) return
  const page = rows.slice(0, STATEMENT_PAGE)
  hasMoreEntries.value = rows.length > STATEMENT_PAGE
  statementOffset.value = offset + page.length
  if (append) {
    // A movement posted since the last page shifts the offset by one;
    // skip the row already on screen instead of listing it twice.
    const seen = new Set(entries.value.map(e => e.id))
    entries.value = [...entries.value, ...page.filter(e => !seen.has(e.id))]
  } else {
    entries.value = page
  }
}

async function loadMoreEntries() {
  loadingMore.value = true
  try {
    await loadStatement(true)
  } catch (e: unknown) {
    fail(e)
  } finally {
    loadingMore.value = false
  }
}

async function refresh() {
  isLoading.value = true
  try {
    accounts.value = await listAccounts()
    if (!selectedId.value && accounts.value.length > 0) selectedId.value = accounts.value[0]!.id
    await loadStatement()
  } finally {
    isLoading.value = false
  }
}

async function create() {
  if (!newName.value.trim()) return
  try {
    const opening = newOpening.value.trim()
    await createAccount(newName.value.trim(), newKind.value, opening ? normAmount(opening) : undefined)
    newName.value = ''
    newOpening.value = ''
    showAccountModal.value = false
    await refresh()
  } catch (e: unknown) { fail(e) }
}

async function toggleActive() {
  if (!selected.value) return
  try {
    await updateAccount(selected.value.id, !selected.value.is_active)
    await refresh()
  } catch (e: unknown) { fail(e) }
}

async function doTransfer() {
  if (transferring.value) return
  if (!transferFrom.value || !transferTo.value || !transferAmount.value) return
  transferring.value = true
  try {
    await transfer(transferFrom.value, transferTo.value, normAmount(transferAmount.value), transferMemo.value || undefined)
    showTransferModal.value = false
    // Clear the form so reopening the dialog cannot repeat the transfer.
    transferFrom.value = undefined
    transferTo.value = undefined
    transferAmount.value = ''
    transferMemo.value = ''
    await refresh()
  } catch (e: unknown) {
    fail(e)
  } finally {
    transferring.value = false
  }
}

async function doCorrect() {
  if (correcting.value) return
  if (!selectedId.value || !correctAmount.value || !correctMemo.value.trim()) return
  correcting.value = true
  try {
    await correct(selectedId.value, normAmount(correctAmount.value), correctDirection.value, correctMemo.value.trim())
    showCorrectModal.value = false
    correctAmount.value = ''
    correctMemo.value = ''
    await refresh()
  } catch (e: unknown) {
    fail(e)
  } finally {
    correcting.value = false
  }
}

onMounted(refresh)
watch(selectedId, () => loadStatement())
</script>

<template>
  <div
    v-if="can(PERMISSIONS.treasury.read)"
    class="space-y-4 p-4"
  >
    <div class="flex items-center justify-between">
      <h1 class="text-h2">
        {{ t('treasury.title') }}
      </h1>
      <div
        v-if="canWrite"
        class="flex flex-wrap gap-2"
      >
        <UButton
          color="neutral"
          variant="outline"
          icon="i-lucide-plus"
          @click="showAccountModal = true"
        >
          {{ t('treasury.newAccount') }}
        </UButton>
        <UButton
          icon="i-lucide-arrow-left-right"
          :disabled="accounts.length < 2"
          @click="showTransferModal = true"
        >
          {{ t('treasury.transfer') }}
        </UButton>
        <UButton
          color="neutral"
          variant="outline"
          icon="i-lucide-pencil"
          :disabled="!selectedId"
          @click="showCorrectModal = true"
        >
          {{ t('treasury.correct') }}
        </UButton>
      </div>
    </div>

    <div class="grid gap-4 md:grid-cols-3">
      <UCard>
        <template #header>
          {{ t('treasury.accounts') }}
        </template>
        <USkeleton
          v-if="isLoading"
          class="h-24"
        />
        <p
          v-else-if="accounts.length === 0"
          class="text-sm text-muted"
        >
          {{ t('treasury.noAccounts') }}
        </p>
        <ul
          v-else
          class="space-y-1 text-sm"
        >
          <li
            v-for="account in accounts"
            :key="account.id"
          >
            <button
              type="button"
              class="w-full flex justify-between rounded px-2 py-1 hover:bg-surface"
              :class="{ 'bg-surface': account.id === selectedId }"
              @click="selectedId = account.id"
            >
              <span>{{ account.name }}</span>
              <span
                class="font-mono"
                :class="{ 'text-error': Number(account.balance) < 0 }"
              >{{ formatMoney(account.balance) }}</span>
            </button>
          </li>
        </ul>
      </UCard>

      <UCard class="md:col-span-2">
        <template #header>
          <div class="flex items-center justify-between gap-2">
            <span>{{ selected ? selected.name : t('treasury.statement') }}</span>
            <div
              v-if="selected && canWrite"
              class="flex items-center gap-2"
            >
              <UBadge
                v-if="!selected.is_active"
                color="neutral"
              >
                {{ t('treasury.inactive') }}
              </UBadge>
              <UButton
                size="xs"
                color="neutral"
                variant="ghost"
                @click="toggleActive"
              >
                {{ t(selected.is_active ? 'treasury.deactivate' : 'treasury.activate') }}
              </UButton>
            </div>
          </div>
        </template>
        <USkeleton
          v-if="isLoading"
          class="h-24"
        />
        <p
          v-else-if="entries.length === 0"
          class="text-sm text-muted"
        >
          {{ t('treasury.noEntries') }}
        </p>
        <ul
          v-else
          class="space-y-1 text-sm"
        >
          <li
            v-for="entry in entries"
            :key="entry.id"
            class="flex justify-between gap-2"
          >
            <span class="truncate">{{ formatDate(entry.at) }} · {{ t(`treasury.kind.${entry.kind}`) }}{{ entry.memo ? ' — ' + entry.memo : '' }}</span>
            <span
              class="font-mono shrink-0"
              :class="{ 'text-error': isOut(entry.kind) }"
            >{{ isOut(entry.kind) ? '−' : '' }}{{ formatMoney(entry.amount) }}</span>
          </li>
        </ul>
        <div
          v-if="!isLoading && hasMoreEntries"
          class="mt-3 flex justify-center"
        >
          <UButton
            data-testid="treasury-load-more"
            color="neutral"
            variant="outline"
            size="sm"
            :loading="loadingMore"
            @click="loadMoreEntries"
          >
            {{ t('treasury.loadMore') }}
          </UButton>
        </div>
      </UCard>
    </div>

    <UModal
      v-model:open="showAccountModal"
      :title="t('treasury.newAccount')"
    >
      <template #body>
        <div class="space-y-3 p-4">
          <UFormField :label="t('treasury.accountName')">
            <UInput v-model="newName" />
          </UFormField>
          <UFormField :label="t('treasury.accountKind')">
            <USelectMenu
              v-model="newKind"
              value-key="value"
              :items="[
                { label: t('treasury.kindCash'), value: 'cash' },
                { label: t('treasury.kindBank'), value: 'bank' }
              ]"
            />
          </UFormField>
          <UFormField :label="t('treasury.openingBalance')">
            <UInput
              v-model="newOpening"
              inputmode="decimal"
              placeholder="0.00"
            />
          </UFormField>
        </div>
      </template>
      <template #footer>
        <div class="flex justify-end gap-2 p-2">
          <UButton
            color="neutral"
            variant="ghost"
            @click="showAccountModal = false"
          >
            {{ t('common.close') }}
          </UButton>
          <UButton @click="create">
            {{ t('treasury.create') }}
          </UButton>
        </div>
      </template>
    </UModal>

    <UModal
      v-model:open="showTransferModal"
      :title="t('treasury.transfer')"
    >
      <template #body>
        <div class="space-y-3 p-4">
          <UFormField :label="t('treasury.fromAccount')">
            <USelectMenu
              v-model="transferFrom"
              value-key="value"
              :placeholder="t('treasury.fromAccount')"
              :items="activeAccounts.map(a => ({ label: a.name, value: a.id }))"
            />
          </UFormField>
          <UFormField :label="t('treasury.toAccount')">
            <USelectMenu
              v-model="transferTo"
              value-key="value"
              :placeholder="t('treasury.toAccount')"
              :items="activeAccounts.map(a => ({ label: a.name, value: a.id }))"
            />
          </UFormField>
          <UFormField :label="t('treasury.amount')">
            <UInput
              v-model="transferAmount"
              inputmode="decimal"
            />
          </UFormField>
          <UFormField :label="t('treasury.memo')">
            <UInput v-model="transferMemo" />
          </UFormField>
        </div>
      </template>
      <template #footer>
        <div class="flex justify-end gap-2 p-2">
          <UButton
            color="neutral"
            variant="ghost"
            @click="showTransferModal = false"
          >
            {{ t('common.close') }}
          </UButton>
          <UButton
            :loading="transferring"
            :disabled="transferring"
            @click="doTransfer"
          >
            {{ t('treasury.transfer') }}
          </UButton>
        </div>
      </template>
    </UModal>

    <UModal
      v-model:open="showCorrectModal"
      :title="t('treasury.correct')"
    >
      <template #body>
        <div class="space-y-3 p-4">
          <UFormField :label="t('treasury.correctionDirection')">
            <USelectMenu
              v-model="correctDirection"
              value-key="value"
              :items="[
                { label: t('treasury.kind.correction_in'), value: 'in' },
                { label: t('treasury.kind.correction_out'), value: 'out' }
              ]"
            />
          </UFormField>
          <UFormField :label="t('treasury.amount')">
            <UInput
              v-model="correctAmount"
              inputmode="decimal"
            />
          </UFormField>
          <UFormField :label="t('treasury.correctMemo')">
            <UInput v-model="correctMemo" />
          </UFormField>
        </div>
      </template>
      <template #footer>
        <div class="flex justify-end gap-2 p-2">
          <UButton
            color="neutral"
            variant="ghost"
            @click="showCorrectModal = false"
          >
            {{ t('common.close') }}
          </UButton>
          <UButton
            :loading="correcting"
            :disabled="correcting || !correctMemo.trim()"
            @click="doCorrect"
          >
            {{ t('treasury.correct') }}
          </UButton>
        </div>
      </template>
    </UModal>
  </div>
</template>
