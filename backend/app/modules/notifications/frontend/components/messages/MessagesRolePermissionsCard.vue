<script setup lang="ts">
import type { ApiResponse } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'

interface RoleEntry {
  id: string
  name: string
  is_system: boolean
  effective_permissions: string[]
}

const { t, te } = useI18n()
const api = useApi()
const { can, isAdmin } = usePermissions()

const canViewMatrix = computed(() => isAdmin.value || can(PERMISSIONS.admin.rolesRead))
const canOpenUsers = computed(() => can(PERMISSIONS.users.read))

const expanded = ref(false)
const loading = ref(false)
const loadError = ref(false)
const roles = ref<RoleEntry[]>([])
const loaded = ref(false)

const trackedPermissions = computed(() => [
  {
    code: PERMISSIONS.notifications.logsRead,
    label: t('notifications.messages.permissions.columns.logsRead')
  },
  {
    code: PERMISSIONS.notifications.preferencesRead,
    label: t('notifications.messages.permissions.columns.preferencesRead')
  },
  {
    code: PERMISSIONS.notifications.send,
    label: t('notifications.messages.permissions.columns.send')
  },
  {
    code: PERMISSIONS.notifications.logsManage,
    label: t('notifications.messages.permissions.columns.logsManage')
  }
])

async function loadRoles() {
  if (loaded.value || loading.value) return
  loading.value = true
  loadError.value = false
  try {
    const res = await api.get<ApiResponse<RoleEntry[]>>('/api/v1/roles', { errorToast: false })
    roles.value = res.data
    loaded.value = true
  } catch {
    loadError.value = true
  } finally {
    loading.value = false
  }
}

function toggle() {
  expanded.value = !expanded.value
  if (expanded.value && !loaded.value) {
    void loadRoles()
  }
}

function roleLabel(role: RoleEntry): string {
  const key = `settings.roles.${role.name}`
  if (te(key)) return t(key)
  return role.name
}

function hasPerm(role: RoleEntry, code: string): boolean {
  return role.effective_permissions.some(granted =>
    granted === '*'
    || granted === code
    || (granted.endsWith('.*') && code.startsWith(granted.slice(0, -1)))
  )
}
</script>

<template>
  <section
    v-if="canViewMatrix"
    class="rounded-lg border border-default bg-surface"
    data-testid="messages-role-permissions"
  >
    <button
      type="button"
      class="flex w-full items-center justify-between gap-3 px-4 py-3 text-start text-sm font-medium text-default hover:bg-surface-muted transition-colors"
      :aria-expanded="expanded"
      @click="toggle"
    >
      <span class="flex items-center gap-2">
        <UIcon
          name="i-lucide-shield-check"
          class="h-4 w-4 text-muted"
        />
        <span>{{ t('notifications.messages.permissions.title') }}</span>
      </span>
      <UIcon
        :name="expanded ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'"
        class="h-4 w-4 text-muted"
      />
    </button>

    <div
      v-if="expanded"
      class="border-t border-default px-4 py-3 space-y-3"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <p class="text-xs text-muted">
          {{ t('notifications.messages.permissions.description') }}
        </p>
        <UButton
          v-if="canOpenUsers"
          to="/settings/people/users"
          size="xs"
          color="neutral"
          variant="outline"
          icon="i-lucide-users"
          :label="t('notifications.messages.permissions.manageRolesLink')"
        />
      </div>

      <USkeleton
        v-if="loading"
        class="h-24 w-full"
      />

      <p
        v-else-if="loadError"
        class="text-xs text-error"
      >
        {{ t('notifications.messages.permissions.loadError') }}
      </p>

      <div
        v-else
        class="overflow-x-auto"
      >
        <table class="w-full text-sm">
          <thead>
            <tr class="border-b border-default text-xs text-muted">
              <th class="py-2 pe-4 text-start font-medium">
                {{ t('notifications.messages.permissions.columns.role') }}
              </th>
              <th
                v-for="col in trackedPermissions"
                :key="col.code"
                class="px-3 py-2 text-center font-medium"
              >
                {{ col.label }}
              </th>
            </tr>
          </thead>
          <tbody class="divide-y divide-default">
            <tr
              v-for="role in roles"
              :key="role.id"
            >
              <td class="py-2 pe-4 font-medium text-default">
                {{ roleLabel(role) }}
              </td>
              <td
                v-for="col in trackedPermissions"
                :key="col.code"
                class="px-3 py-2 text-center"
              >
                <UIcon
                  v-if="hasPerm(role, col.code)"
                  name="i-lucide-check"
                  class="inline-block h-4 w-4 text-success"
                  :aria-label="t('notifications.messages.permissions.allowed')"
                />
                <UIcon
                  v-else
                  name="i-lucide-minus"
                  class="inline-block h-4 w-4 text-muted"
                  :aria-label="t('notifications.messages.permissions.denied')"
                />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>
