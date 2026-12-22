<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import MessagesLogView from '../components/messages/MessagesLogView.vue'
import MessagesRolePermissionsCard from '../components/messages/MessagesRolePermissionsCard.vue'

definePageMeta({ middleware: ['auth'] })

const { t } = useI18n()
const { can, isAdmin } = usePermissions()

if (!can(PERMISSIONS.notifications.logsRead)) {
  await navigateTo('/')
}

useHead({
  title: () => t('notifications.messages.title')
})
</script>

<template>
  <div class="space-y-6">
    <div>
      <h1 class="text-h1 text-default">
        {{ t('notifications.messages.title') }}
      </h1>
      <p class="mt-1 text-body text-muted">
        {{ t('notifications.messages.description') }}
      </p>
    </div>

    <MessagesLogView sync-url />

    <MessagesRolePermissionsCard v-if="isAdmin" />
  </div>
</template>
