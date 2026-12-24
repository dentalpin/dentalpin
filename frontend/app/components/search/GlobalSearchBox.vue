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
const { query, groups, loading, failed, searched, available, filter, reset } = useGlobalSearch()

// One colour AND one icon per type, so the type never depends on colour
// alone. Full class names (no string building) so Tailwind keeps them.
interface TypeStyle { icon: string, chip: string, chipActive: string, strip: string, dot: string }
const TYPE_STYLES: Record<string, TypeStyle> = {
  patients: {
    icon: 'i-lucide-users',
    chip: 'text-blue-700 border-blue-200 dark:text-blue-300 dark:border-blue-800',
    chipActive: 'bg-blue-600 text-white border-blue-600 dark:bg-blue-500 dark:border-blue-500',
    strip: 'bg-blue-50 text-blue-800 dark:bg-blue-950/50 dark:text-blue-200',
    dot: 'text-blue-600 dark:text-blue-300'
  },
  appointments: {
    icon: 'i-lucide-calendar',
    chip: 'text-violet-700 border-violet-200 dark:text-violet-300 dark:border-violet-800',
    chipActive: 'bg-violet-600 text-white border-violet-600 dark:bg-violet-500 dark:border-violet-500',
    strip: 'bg-violet-50 text-violet-800 dark:bg-violet-950/50 dark:text-violet-200',
    dot: 'text-violet-600 dark:text-violet-300'
  },
  budgets: {
    icon: 'i-lucide-file-text',
    chip: 'text-amber-700 border-amber-200 dark:text-amber-300 dark:border-amber-800',
    chipActive: 'bg-amber-600 text-white border-amber-600 dark:bg-amber-500 dark:border-amber-500',
    strip: 'bg-amber-50 text-amber-900 dark:bg-amber-950/50 dark:text-amber-200',
    dot: 'text-amber-600 dark:text-amber-300'
  },
  invoices: {
    icon: 'i-lucide-receipt',
    chip: 'text-rose-700 border-rose-200 dark:text-rose-300 dark:border-rose-800',
    chipActive: 'bg-rose-600 text-white border-rose-600 dark:bg-rose-500 dark:border-rose-500',
    strip: 'bg-rose-50 text-rose-800 dark:bg-rose-950/50 dark:text-rose-200',
    dot: 'text-rose-600 dark:text-rose-300'
  },
  payments: {
    icon: 'i-lucide-wallet',
    chip: 'text-emerald-700 border-emerald-200 dark:text-emerald-300 dark:border-emerald-800',
    chipActive: 'bg-emerald-600 text-white border-emerald-600 dark:bg-emerald-500 dark:border-emerald-500',
    strip: 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200',
    dot: 'text-emerald-600 dark:text-emerald-300'
  }
}
const FALLBACK_STYLE: TypeStyle = {
  icon: 'i-lucide-search',
  chip: 'text-muted border-[var(--color-border)]',
  chipActive: 'bg-(--color-primary) text-white border-transparent',
  strip: 'bg-(--color-surface-muted) text-default',
  dot: 'text-muted'
}
function styleOf(key: string): TypeStyle {
  return TYPE_STYLES[key] ?? FALLBACK_STYLE
}

function typeLabel(item: { key: string, label: string }): string {
  const key = `search.groups.${item.key}`
  return te(key) ? t(key) : item.label
}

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
  return typeLabel(group)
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
      <div
        v-if="hasText && available.length > 1"
        role="group"
        :aria-label="t('search.filterLabel')"
        class="flex flex-wrap gap-2 mb-2"
      >
        <button
          type="button"
          class="px-3 py-1 rounded-full border text-caption font-medium transition"
          :class="filter === null ? FALLBACK_STYLE.chipActive : 'border-[var(--color-border)] text-default hover:bg-(--color-surface-muted)'"
          :aria-pressed="filter === null"
          @click="filter = null"
        >
          {{ t('search.all') }}
        </button>
        <button
          v-for="item in available"
          :key="item.key"
          type="button"
          class="inline-flex items-center gap-1.5 px-3 py-1 rounded-full border text-caption font-medium transition"
          :class="filter === item.key ? styleOf(item.key).chipActive : `${styleOf(item.key).chip} hover:bg-(--color-surface-muted)`"
          :aria-pressed="filter === item.key"
          @click="filter = item.key"
        >
          <UIcon
            :name="styleOf(item.key).icon"
            class="w-3.5 h-3.5"
          />
          {{ typeLabel(item) }}
        </button>
      </div>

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
          <h3
            class="flex items-center gap-2 px-4 py-1.5 text-caption font-semibold uppercase tracking-wide"
            :class="styleOf(group.key).strip"
          >
            <UIcon
              :name="styleOf(group.key).icon"
              class="w-4 h-4"
            />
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
                <UIcon
                  :name="styleOf(group.key).icon"
                  class="w-4 h-4 shrink-0"
                  :class="styleOf(group.key).dot"
                  aria-hidden="true"
                />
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
          <div
            v-if="group.has_more"
            class="px-4 py-2"
          >
            <button
              v-if="filter === null"
              type="button"
              class="text-caption font-medium hover:underline"
              :class="styleOf(group.key).dot"
              @click="filter = group.key"
            >
              {{ t('search.showMore', { type: groupLabel(group).toLowerCase() }) }}
            </button>
            <p
              v-else
              class="text-caption text-muted"
            >
              {{ t('search.more') }}
            </p>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>
