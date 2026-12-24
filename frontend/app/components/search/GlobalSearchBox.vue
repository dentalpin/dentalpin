<script setup lang="ts">
import type { GlobalSearchGroup, GlobalSearchHit } from '~/composables/useGlobalSearch'
import { GLOBAL_SEARCH_MIN_LENGTH } from '~/composables/useGlobalSearch'
import { intlLocale } from '~/utils/intlLocale'

/**
 * One search box for records across modules (#1875): patients,
 * appointments, quotes, invoices and payments, grouped by type. The server
 * returns only what the signed-in user can already open.
 */
const props = withDefaults(defineProps<{
  inputId?: string
  autofocus?: boolean
}>(), {
  inputId: 'global-search-input',
  autofocus: false
})

const emit = defineEmits<{ navigate: [] }>()

const { t, te, locale } = useI18n()
const currency = useCurrency()
const { query, groups, loading, failed, searched, reset } = useGlobalSearch()

const activeIndex = ref(0)

const flatHits = computed(() => groups.value.flatMap(g => g.hits))
const hasText = computed(() => query.value.trim().length >= GLOBAL_SEARCH_MIN_LENGTH)
const showEmpty = computed(
  () => hasText.value && searched.value && !loading.value && !failed.value && flatHits.value.length === 0
)

watch(groups, () => {
  activeIndex.value = 0
})

function groupLabel(group: GlobalSearchGroup): string {
  const key = `search.groups.${group.key}`
  return te(key) ? t(key) : group.label
}

function indexOf(group: GlobalSearchGroup, hit: GlobalSearchHit): number {
  let offset = 0
  for (const g of groups.value) {
    if (g === group) return offset + g.hits.indexOf(hit)
    offset += g.hits.length
  }
  return -1
}

function formatDate(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  // A date-only value is a calendar day, not an instant: read it as local.
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value)
  const shown = dateOnly ? new Date(`${value}T00:00:00`) : date
  return shown.toLocaleDateString(intlLocale(locale.value), {
    day: 'numeric',
    month: 'short',
    year: 'numeric'
  })
}

function go(hit: GlobalSearchHit) {
  emit('navigate')
  reset()
  navigateTo(hit.to)
}

function onKeydown(event: KeyboardEvent) {
  const total = flatHits.value.length
  if (event.key === 'ArrowDown' && total > 0) {
    event.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % total
  } else if (event.key === 'ArrowUp' && total > 0) {
    event.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + total) % total
  } else if (event.key === 'Enter' && total > 0) {
    event.preventDefault()
    const hit = flatHits.value[activeIndex.value]
    if (hit) go(hit)
  } else if (event.key === 'Escape' && query.value) {
    event.stopPropagation()
    reset()
  }
}

onMounted(() => {
  if (props.autofocus) {
    nextTick(() => document.getElementById(props.inputId)?.focus())
  }
})

onBeforeUnmount(reset)
</script>

<template>
  <div class="w-full">
    <div class="flex items-center gap-2 px-3 py-2.5 rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-(--color-surface) focus-within:border-[var(--color-primary)]">
      <UIcon
        name="i-lucide-search"
        class="w-5 h-5 text-muted shrink-0"
      />
      <input
        :id="inputId"
        v-model="query"
        type="text"
        role="combobox"
        aria-expanded="true"
        :aria-controls="`${inputId}-results`"
        :placeholder="t('search.placeholder')"
        :aria-label="t('search.label')"
        class="flex-1 bg-transparent border-0 outline-0 text-body text-default placeholder:text-subtle"
        autocomplete="off"
        autocorrect="off"
        spellcheck="false"
        maxlength="100"
        @keydown="onKeydown"
      >
      <UIcon
        v-if="loading"
        name="i-lucide-loader-circle"
        class="w-4 h-4 text-muted animate-spin shrink-0"
      />
      <button
        v-else-if="query"
        type="button"
        class="text-muted hover:text-default shrink-0"
        :aria-label="t('search.clear')"
        @click="reset"
      >
        <UIcon
          name="i-lucide-x"
          class="w-4 h-4"
        />
      </button>
    </div>

    <div
      :id="`${inputId}-results`"
      role="listbox"
      class="mt-2"
      aria-live="polite"
    >
      <p
        v-if="!hasText"
        class="px-1 text-caption text-muted"
      >
        {{ t('search.hint') }}
      </p>
      <p
        v-else-if="failed"
        class="px-1 py-3 text-body text-muted"
      >
        {{ t('search.error') }}
      </p>
      <p
        v-else-if="showEmpty"
        class="px-1 py-3 text-body text-muted"
      >
        {{ t('search.empty') }}
      </p>

      <div
        v-else-if="groups.length > 0"
        class="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-(--color-surface) overflow-hidden max-h-[60vh] overflow-y-auto"
      >
        <section
          v-for="group in groups"
          :key="group.key"
        >
          <h3 class="px-4 pt-3 pb-1 text-caption font-medium uppercase tracking-wide text-muted">
            {{ groupLabel(group) }}
          </h3>
          <ul>
            <li
              v-for="hit in group.hits"
              :key="hit.id"
              role="option"
              :aria-selected="indexOf(group, hit) === activeIndex"
            >
              <button
                type="button"
                class="w-full flex items-center gap-3 px-4 py-2 text-start transition"
                :class="indexOf(group, hit) === activeIndex ? 'bg-(--color-primary-soft)' : 'hover:bg-(--color-surface-muted)'"
                @mouseenter="activeIndex = indexOf(group, hit)"
                @click="go(hit)"
              >
                <span class="flex-1 min-w-0">
                  <span class="block text-body text-default truncate">{{ hit.title }}</span>
                  <span
                    v-if="hit.subtitle"
                    class="block text-caption text-muted truncate"
                  >{{ hit.subtitle }}</span>
                </span>
                <span
                  v-if="hit.date || hit.amount"
                  class="shrink-0 text-end text-caption text-muted"
                >
                  <span
                    v-if="hit.amount"
                    class="block text-default tabular-nums"
                  >{{ currency.format(hit.amount) }}</span>
                  <span
                    v-if="hit.date"
                    class="block"
                  >{{ formatDate(hit.date) }}</span>
                </span>
              </button>
            </li>
          </ul>
          <p
            v-if="group.has_more"
            class="px-4 pb-2 text-caption text-muted"
          >
            {{ t('search.more') }}
          </p>
        </section>
      </div>
    </div>
  </div>
</template>
