/**
 * Pending-counter registry for the Home "Pending" card.
 *
 * The card lives in the host, but each module registers its own counter
 * from a plugin in its own layer (permission, endpoint, filters and link),
 * the same way modules call ``registerSettingsPage``. A module that is not
 * installed never registers, so the host never needs to know module names.
 *
 * Module-level state (not ``useState``): the plugin runs on both server and
 * client, so each side builds the same registry independently. A reactive
 * version counter lets consumers re-evaluate when a registration changes.
 */
import type { PermissionValue } from '~/config/permissions'

export type PendingCounterTone = 'default' | 'warning' | 'danger'

export interface PendingQueryContext {
  timeZone?: string | null
  now?: Date
}

/**
 * ``to`` is the screen the counter links to; ``apiUrls`` are the requests
 * whose totals add up to the number. Build both from ONE filter definition
 * so the number always matches the list it opens.
 */
export interface PendingCounterQuery {
  to: string
  apiUrls: readonly string[]
  responseShape: 'paginated' | 'count'
}

export interface PendingCounterSpec {
  /** Unique id; registering the same id again replaces the entry. */
  id: string
  /** Module name as in the active-modules list. */
  module: string
  permission: PermissionValue
  /** i18n key of the label, owned by the module's own locale files. */
  labelKey: string
  icon: string
  tone: PendingCounterTone
  /** Lower first. */
  order?: number
  buildQuery: (ctx?: PendingQueryContext) => PendingCounterQuery
}

const _counters: PendingCounterSpec[] = []

function useRegistryVersion() {
  return useState<number>('pending:registry-version', () => 0)
}

function bumpVersion(): void {
  try {
    const v = useRegistryVersion()
    v.value = v.value + 1
  } catch {
    // Outside a Nuxt context (tests): module-level state still works.
  }
}

export function registerPendingCounter(spec: PendingCounterSpec): void {
  const idx = _counters.findIndex(c => c.id === spec.id)
  if (idx >= 0) _counters.splice(idx, 1, spec)
  else _counters.push(spec)
  bumpVersion()
}

export function unregisterPendingCounter(id: string): void {
  const idx = _counters.findIndex(c => c.id === id)
  if (idx >= 0) _counters.splice(idx, 1)
  bumpVersion()
}

/** Test helper: empty the registry. */
export function clearPendingCounters(): void {
  _counters.splice(0, _counters.length)
  bumpVersion()
}

export function listPendingCounters(): PendingCounterSpec[] {
  try {
    // Track the version so computeds re-run after a registration.
    void useRegistryVersion().value
  } catch {
    // No Nuxt context: not reactive, still correct.
  }
  return [..._counters].sort((a, b) => (a.order ?? 100) - (b.order ?? 100))
}
