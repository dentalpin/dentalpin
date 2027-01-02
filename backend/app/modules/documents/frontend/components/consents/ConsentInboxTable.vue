<script setup lang="ts">
import type { ConsentInboxRow } from '../../composables/useConsentInbox'

const props = defineProps<{ rows: ConsentInboxRow[], canWrite: boolean, busy?: boolean }>()
const emit = defineEmits<{
  prepare: [row: ConsentInboxRow]
  resend: [row: ConsentInboxRow]
  viewPdf: [row: ConsentInboxRow]
  remove: [row: ConsentInboxRow]
}>()
const { t, locale } = useI18n()

function when(value: string | null | undefined, withTime = true): string {
  if (!value) return ''
  return new Date(value).toLocaleString(locale.value, withTime
    ? { dateStyle: 'medium', timeStyle: 'short' }
    : { dateStyle: 'medium' })
}

const hasRows = computed(() => props.rows.length > 0)
</script>

<template>
  <div
    v-if="hasRows"
    class="overflow-x-auto rounded-lg border border-default"
  >
    <table
      class="w-full min-w-[760px] text-sm"
      data-testid="consents-table"
    >
      <thead class="bg-elevated/50 text-left text-xs uppercase text-muted-foreground">
        <tr>
          <th class="px-3 py-2">
            {{ t('documents.consents.columns.patient') }}
          </th>
          <th class="px-3 py-2">
            {{ t('documents.consents.columns.treatment') }}
          </th>
          <th class="px-3 py-2">
            {{ t('documents.consents.columns.document') }}
          </th>
          <th class="hidden px-3 py-2 xl:table-cell">
            {{ t('documents.consents.columns.professional') }}
          </th>
          <th class="px-3 py-2">
            {{ t('documents.consents.columns.status') }}
          </th>
          <th class="px-3 py-2 text-right">
            {{ t('documents.consents.columns.action') }}
          </th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="row.key"
          class="border-t border-default align-top"
          :data-testid="`consent-row-${row.status}`"
        >
          <td class="px-3 py-2">
            <p class="font-medium">
              {{ row.patient.name }}
            </p>
            <p
              v-if="row.patient.is_minor"
              class="text-xs text-warning"
              data-testid="consent-row-minor"
            >
              {{ t('documents.consents.minorSigns') }}
            </p>
          </td>
          <td class="px-3 py-2">
            <template v-if="row.treatment">
              <p>{{ row.treatment.name }}</p>
              <p
                v-if="row.appointment"
                class="text-xs text-muted-foreground"
              >
                {{ t('documents.consents.appointmentOn', { date: when(row.appointment.start) }) }}
              </p>
            </template>
            <span
              v-else
              class="text-muted-foreground"
            >—</span>
          </td>
          <td class="px-3 py-2">
            {{ row.template?.title || row.document?.title }}
            <p
              v-if="row.professional"
              class="text-xs text-muted-foreground xl:hidden"
            >
              {{ row.professional.name }}
            </p>
          </td>
          <td class="hidden px-3 py-2 xl:table-cell">
            {{ row.professional?.name }}
          </td>
          <td class="px-3 py-2">
            <UBadge
              :color="row.status === 'missing' ? 'warning' : row.status === 'signed' ? 'success' : row.status === 'revoked' ? 'error' : 'neutral'"
              variant="subtle"
            >
              {{ t(`documents.consents.tiles.${row.status}`) }}
            </UBadge>
            <p
              v-if="row.status === 'pending' && row.document?.link_state"
              class="mt-1 text-xs text-muted-foreground"
            >
              {{ t(`documents.consents.linkState.${row.document.link_state}`) }}
            </p>
            <p
              v-else-if="row.document?.evidence_at"
              class="mt-1 text-xs text-muted-foreground"
            >
              {{ when(row.document.evidence_at) }}
            </p>
          </td>
          <td class="px-3 py-2 text-right">
            <div class="flex flex-col items-end gap-2 xl:flex-row xl:flex-wrap xl:justify-end">
              <UButton
                v-if="row.status === 'missing' && canWrite"
                size="xs"
                data-testid="consent-action-prepare"
                @click="emit('prepare', row)"
              >
                {{ t('documents.consents.actions.prepare') }}
              </UButton>
              <template v-if="row.status === 'pending' && canWrite">
                <UButton
                  size="xs"
                  :disabled="busy"
                  data-testid="consent-action-resend"
                  @click="emit('resend', row)"
                >
                  {{ t('documents.consents.actions.resend') }}
                </UButton>
                <UButton
                  size="xs"
                  color="error"
                  variant="outline"
                  :disabled="busy"
                  data-testid="consent-action-delete"
                  @click="emit('remove', row)"
                >
                  {{ t('documents.consents.actions.delete') }}
                </UButton>
              </template>
              <UButton
                v-if="row.status === 'signed' || row.status === 'revoked'"
                size="xs"
                variant="outline"
                data-testid="consent-action-pdf"
                @click="emit('viewPdf', row)"
              >
                {{ t('documents.consents.actions.viewPdf') }}
              </UButton>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
