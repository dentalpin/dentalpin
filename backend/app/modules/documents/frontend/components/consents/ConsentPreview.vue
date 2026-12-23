<script setup lang="ts">
// What the patient will read: the data strip plus the text. ``bodyHtml`` is the
// server-sanitised output of ``render_consent_body`` with the blanks wrapped in
// ``span.consent-blank`` (only in the preview response).
export interface ConsentPreviewStrip {
  patient_name: string | null
  patient_id_document: string | null
  patient_birth_date: string | null
  professional_name: string | null
  professional_license: string | null
}

defineProps<{ title: string, bodyHtml: string, strip: ConsentPreviewStrip }>()
const { t } = useI18n()
</script>

<template>
  <article
    class="rounded-lg border border-default p-5 space-y-4"
    data-testid="consent-preview"
  >
    <h2 class="text-xl font-semibold text-primary">
      {{ title }}
    </h2>
    <dl class="grid gap-3 rounded-md bg-elevated/50 p-3 text-sm sm:grid-cols-2">
      <div>
        <dt class="text-xs uppercase text-muted-foreground">
          {{ t('documents.consent.patient') }}
        </dt>
        <dd class="font-medium">
          {{ strip.patient_name }}
        </dd>
        <dd
          v-if="strip.patient_id_document"
          class="text-muted-foreground"
        >
          {{ strip.patient_id_document }}
        </dd>
        <dd
          v-if="strip.patient_birth_date"
          class="text-muted-foreground"
        >
          {{ strip.patient_birth_date }}
        </dd>
      </div>
      <div>
        <dt class="text-xs uppercase text-muted-foreground">
          {{ t('documents.consent.practitioner') }}
        </dt>
        <dd class="font-medium">
          {{ strip.professional_name }}
        </dd>
        <dd
          v-if="strip.professional_license"
          class="text-muted-foreground"
        >
          {{ t('documents.consent.licenseNumber') }} {{ strip.professional_license }}
        </dd>
      </div>
    </dl>
    <!-- eslint-disable vue/no-v-html -- sanitised server-side by render_consent_body -->
    <div
      class="consent-preview-body"
      data-testid="consent-preview-body"
      v-html="bodyHtml"
    />
    <!-- eslint-enable vue/no-v-html -->
  </article>
</template>

<style scoped>
.consent-preview-body { line-height: 1.6; overflow-wrap: anywhere; }
.consent-preview-body :deep(p),
.consent-preview-body :deep(ul),
.consent-preview-body :deep(ol) { margin-bottom: 0.75rem; }
.consent-preview-body :deep(h2),
.consent-preview-body :deep(h3),
.consent-preview-body :deep(h4) { font-weight: 600; margin: 1rem 0 0.4rem; }
.consent-preview-body :deep(ul) { list-style: disc; padding-inline-start: 1.5rem; }
.consent-preview-body :deep(ol) { list-style: decimal; padding-inline-start: 1.5rem; }
.consent-preview-body :deep(.consent-blank) {
  background: #fde68a;
  border-radius: 0.25rem;
  padding: 0 0.25rem;
  font-weight: 600;
}
</style>
