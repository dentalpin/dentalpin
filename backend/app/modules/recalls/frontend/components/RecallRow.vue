<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Recall, RecallContactAttempt } from '../composables/useRecalls'
import { errorDetail } from '~~/app/utils/error'
import { parseDateOnly } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'

interface Props { recall: Recall }
const props = defineProps<Props>()

const emit = defineEmits<{
  changed: [recall: Recall]
  delete: [recall: Recall]
}>()

const { t, locale } = useI18n()
const toast = useToast()
const recallsApi = useRecalls()
const { currentClinic } = useClinic()

const logOpen = ref(false)
const snoozeOpen = ref(false)
const snoozeMonths = ref(3)
const isBusy = ref(false)

const patient = computed(() => props.recall.patient ?? null)
const isClosed = computed(() => ['done', 'cancelled'].includes(props.recall.status))

const callable = computed(
  () =>
    !!patient.value?.phone
    && !patient.value?.do_not_contact
    && patient.value?.status !== 'archived'
)

const phoneHref = computed(() =>
  patient.value?.phone ? `tel:${patient.value.phone}` : undefined
)

const monthLabel = computed(() => {
  const recall = props.recall
  const date = parseDateOnly(recall.due_date || recall.due_month)
  const label = new Intl.DateTimeFormat(intlLocale(locale.value), {
    month: 'short',
    // The patient history mixes years: "Jan" alone would be ambiguous.
    ...(date.getFullYear() !== new Date().getFullYear() ? { year: 'numeric' as const } : {}),
    ...(recall.due_date ? { day: 'numeric' as const } : {})
  }).format(date)
  return recall.due_date ? label : t('recalls.monthWithoutDay', { month: label.replace(/\.$/, '') })
})

// Logged attempts (#1427): read each time the row is expanded (others may
// have logged since), and re-read while open after this row logs one.
const attemptsOpen = ref(false)
const attempts = ref<RecallContactAttempt[] | null>(null)
const attemptsLoading = ref(false)
const attemptsError = ref(false)

const attemptFormatter = computed(() => new Intl.DateTimeFormat(intlLocale(locale.value), {
  dateStyle: 'short',
  timeStyle: 'short',
  timeZone: currentClinic.value?.timezone || 'UTC'
}))

async function loadAttempts() {
  attemptsLoading.value = true
  attemptsError.value = false
  try {
    const res = await recallsApi.listAttempts(props.recall.id)
    attempts.value = res.data
  } catch {
    attemptsError.value = true
  } finally {
    attemptsLoading.value = false
  }
}

async function toggleAttempts() {
  attemptsOpen.value = !attemptsOpen.value
  if (attemptsOpen.value) await loadAttempts()
}

async function refreshAttempts() {
  if (attemptsOpen.value) await loadAttempts()
}

async function quickNoAnswer() {
  if (isBusy.value) return
  isBusy.value = true
  try {
    await recallsApi.logAttempt(props.recall.id, {
      channel: 'phone',
      outcome: 'no_answer'
    })
    void refreshAttempts()
    const updated = await recallsApi.get(props.recall.id)
    emit('changed', updated.data)
  } catch (e) {
    toast.add({ title: t('common.error'), description: errorDetail(e), color: 'error' })
  } finally {
    isBusy.value = false
  }
}

async function bookAppointment() {
  await navigateTo(
    `/appointments?patient_id=${props.recall.patient_id}&recall_id=${props.recall.id}&new=1`
  )
}

async function snooze() {
  if (isBusy.value) return
  isBusy.value = true
  try {
    const res = await recallsApi.snooze(props.recall.id, snoozeMonths.value)
    snoozeOpen.value = false
    emit('changed', res.data)
  } catch (e) {
    toast.add({ title: t('common.error'), description: errorDetail(e), color: 'error' })
  } finally {
    isBusy.value = false
  }
}

// Cancel closes the recall permanently and mark-done closes it for the
// cycle — neither has an undo endpoint, so both confirm first (issue #101).
const confirmAction = ref<'cancel' | 'done' | null>(null)

const patientName = computed(() =>
  patient.value ? `${patient.value.first_name} ${patient.value.last_name}` : ''
)

async function cancelRecall() {
  if (isBusy.value) return
  isBusy.value = true
  try {
    const res = await recallsApi.cancel(props.recall.id)
    emit('changed', res.data)
  } finally {
    isBusy.value = false
  }
}

async function markDone() {
  if (isBusy.value) return
  isBusy.value = true
  try {
    const res = await recallsApi.markDone(props.recall.id)
    emit('changed', res.data)
  } finally {
    isBusy.value = false
  }
}

async function runConfirmedAction() {
  const action = confirmAction.value
  if (!action) return
  try {
    if (action === 'cancel') await cancelRecall()
    else await markDone()
  } finally {
    confirmAction.value = null
  }
}

const priorityChipColour = computed<'error' | 'info' | 'neutral'>(() => {
  switch (props.recall.priority) {
    case 'high': return 'error'
    case 'normal': return 'info'
    default: return 'neutral'
  }
})

async function onAttemptLogged() {
  logOpen.value = false
  void refreshAttempts()
  const updated = await recallsApi.get(props.recall.id)
  emit('changed', updated.data)
}
</script>

<template>
  <div class="rounded-token-md border border-default bg-default p-3 flex flex-col gap-2">
    <div class="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-3">
      <div class="flex-1 min-w-0">
        <div class="flex items-center gap-2 flex-wrap">
          <NuxtLink
            v-if="patient"
            :to="`/patients/${patient.id}`"
            class="font-medium text-default hover:underline"
          >
            {{ patient.first_name }} {{ patient.last_name }}
          </NuxtLink>
          <UBadge
            :color="priorityChipColour"
            variant="subtle"
            size="xs"
          >
            {{ t(`recalls.priority.${recall.priority}`) }}
          </UBadge>
          <UBadge
            variant="soft"
            size="xs"
          >
            {{ t(`recalls.reasons.${recall.reason}`) }}
          </UBadge>
          <UBadge
            variant="soft"
            color="neutral"
            size="xs"
          >
            {{ t(`recalls.status.${recall.status}`) }}
          </UBadge>
        </div>
        <div class="text-caption text-subtle mt-1 flex flex-wrap gap-x-3 gap-y-0.5">
          <span>{{ monthLabel }}</span>
          <span
            v-if="recall.linked_appointment_id"
            class="inline-flex items-center gap-1"
          >
            <UIcon
              name="i-lucide-calendar-check"
              class="size-3"
            />
            {{ t('recalls.appointmentLinked') }}
          </span>
          <span v-if="recall.last_attempt">
            {{ t('recalls.attempts.last') }} · {{ attemptFormatter.format(new Date(recall.last_attempt.attempted_at)) }}
            · {{ t(`recalls.outcome.${recall.last_attempt.outcome}`) }}
          </span>
          <span v-if="patient?.phone">📞 <span dir="ltr">{{ patient.phone }}</span></span>
          <button
            v-if="recall.contact_attempt_count > 0"
            type="button"
            class="inline-flex items-center gap-0.5 hover:underline"
            :aria-expanded="attemptsOpen"
            data-testid="recall-attempts-toggle"
            @click="toggleAttempts"
          >
            {{ t('recalls.attempts.toggle', { count: recall.contact_attempt_count }) }}
            <UIcon
              :name="attemptsOpen ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'"
              class="size-3"
            />
          </button>
        </div>
        <p
          v-if="recall.reason_note"
          class="text-sm text-subtle mt-1 line-clamp-2"
        >
          {{ recall.reason_note }}
        </p>
      </div>

      <div
        v-if="!isClosed"
        class="flex gap-1 sm:gap-2 flex-wrap"
      >
        <UButton
          v-if="callable"
          :href="phoneHref"
          icon="i-lucide-phone"
          size="sm"
          color="primary"
          variant="soft"
        >
          {{ t('recalls.actions.call') }}
        </UButton>
        <UButton
          icon="i-lucide-phone-off"
          :aria-label="t('recalls.actions.noAnswer')"
          size="sm"
          variant="ghost"
          color="neutral"
          :loading="isBusy"
          :title="t('recalls.actions.noAnswer')"
          @click="quickNoAnswer"
        />
        <UButton
          icon="i-lucide-list-plus"
          :aria-label="t('recalls.actions.logAttempt')"
          size="sm"
          variant="ghost"
          color="neutral"
          :title="t('recalls.actions.logAttempt')"
          @click="logOpen = true"
        />
        <UButton
          v-if="!recall.linked_appointment_id"
          icon="i-lucide-calendar-plus"
          :aria-label="t('recalls.actions.book')"
          size="sm"
          variant="ghost"
          color="neutral"
          :title="t('recalls.actions.book')"
          @click="bookAppointment"
        />
        <UDropdownMenu
          :items="[
            {
              label: t('recalls.actions.snooze'),
              icon: 'i-lucide-clock',
              onSelect: () => { snoozeOpen = true }
            },
            {
              label: t('recalls.actions.markDone'),
              icon: 'i-lucide-check',
              onSelect: () => { confirmAction = 'done' }
            },
            {
              label: t('recalls.actions.cancel'),
              icon: 'i-lucide-x',
              color: 'error',
              onSelect: () => { confirmAction = 'cancel' }
            }
          ]"
        >
          <UButton
            icon="i-lucide-more-vertical"
            :aria-label="t('common.actions')"
            size="sm"
            variant="ghost"
            color="neutral"
          />
        </UDropdownMenu>
      </div>
    </div>

    <div
      v-if="attemptsOpen"
      class="border-t border-default pt-2"
      data-testid="recall-attempts"
    >
      <p
        v-if="attemptsLoading && attempts === null"
        class="text-caption text-subtle"
      >
        {{ t('common.loading') }}
      </p>
      <p
        v-else-if="attemptsError"
        class="text-caption text-error"
      >
        {{ t('recalls.attempts.loadError') }}
      </p>
      <p
        v-else-if="attempts && attempts.length === 0"
        class="text-caption text-subtle"
      >
        {{ t('recalls.attempts.empty') }}
      </p>
      <ul
        v-else-if="attempts"
        class="space-y-1.5"
      >
        <li
          v-for="a in attempts"
          :key="a.id"
          class="text-sm"
          data-testid="recall-attempt"
        >
          <div class="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-caption text-subtle">
            <span>{{ attemptFormatter.format(new Date(a.attempted_at)) }}</span>
            <span>{{ a.attempted_by_name || t('recalls.attempts.unknownUser') }}</span>
            <UBadge
              variant="soft"
              color="neutral"
              size="xs"
            >
              {{ t(`recalls.channel.${a.channel}`) }}
            </UBadge>
            <UBadge
              variant="subtle"
              size="xs"
            >
              {{ t(`recalls.outcome.${a.outcome}`) }}
            </UBadge>
          </div>
          <p
            v-if="a.note"
            class="text-default whitespace-pre-line break-words"
          >
            {{ a.note }}
          </p>
        </li>
      </ul>
    </div>

    <UModal
      :open="logOpen"
      :title="t('recalls.actions.logAttempt')"
      @update:open="(v: boolean) => { logOpen = v }"
    >
      <template #body>
        <div class="p-4">
          <LogAttemptForm
            :recall-id="recall.id"
            @logged="onAttemptLogged"
            @cancel="logOpen = false"
          />
        </div>
      </template>
    </UModal>

    <UModal
      :open="snoozeOpen"
      :title="t('recalls.snoozePrompt')"
      @update:open="(v: boolean) => { snoozeOpen = v }"
    >
      <template #body>
        <div class="p-4">
          <UInput
            v-model.number="snoozeMonths"
            type="number"
            min="1"
            max="24"
          />
        </div>
      </template>
      <template #footer>
        <div class="flex justify-end gap-2 p-2">
          <UButton
            color="neutral"
            variant="ghost"
            @click="snoozeOpen = false"
          >
            {{ t('actions.cancel') }}
          </UButton>
          <UButton
            color="primary"
            :loading="isBusy"
            @click="snooze"
          >
            {{ t('recalls.actions.snooze') }}
          </UButton>
        </div>
      </template>
    </UModal>

    <!-- Cancel / mark-done confirmation: both close the recall with no undo -->
    <UModal
      :open="!!confirmAction"
      :title="confirmAction === 'cancel'
        ? t('recalls.actions.cancel')
        : t('recalls.actions.markDone')"
      @update:open="(v: boolean) => { if (!v) confirmAction = null }"
    >
      <template #body>
        <p class="p-4 text-sm text-default">
          {{ confirmAction === 'cancel'
            ? t('recalls.confirms.cancel', { name: patientName })
            : t('recalls.confirms.done', { name: patientName }) }}
        </p>
      </template>
      <template #footer>
        <div class="flex justify-end gap-2 p-2">
          <UButton
            color="neutral"
            variant="ghost"
            @click="confirmAction = null"
          >
            {{ t('actions.cancel') }}
          </UButton>
          <UButton
            :color="confirmAction === 'cancel' ? 'error' : 'primary'"
            :loading="isBusy"
            @click="runConfirmedAction"
          >
            {{ confirmAction === 'cancel'
              ? t('recalls.actions.cancel')
              : t('recalls.actions.markDone') }}
          </UButton>
        </div>
      </template>
    </UModal>
  </div>
</template>
