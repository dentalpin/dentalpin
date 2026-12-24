<script setup lang="ts">
import type { ApiResponse } from '~~/app/types'
import { emailPreview } from '../../utils/emailPreview'

type Design = { accent_color: string | null, logo: { filename: string, data: string } | null }
type Options = { current: Design, booking: Design | null }

const props = defineProps<{ clinicId?: string }>()
const api = useApi()
const { t, locale } = useI18n()
const label = (key: string) => t(`notifications.branding.${key}`)
const path = '/api/v1/notifications/email-branding'
const query = { clinic_id: props.clinicId }
const options = shallowRef<Options>()
const color = ref('')
const logo = shallowRef<Design['logo']>(null)
const fileInput = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')
const saved = ref(false)
const preview = ref('')
const retry = ref(0)
const design = computed<Design>(() => ({ accent_color: color.value || null, logo: logo.value }))
const valid = computed(() => !color.value || /^#[0-9a-f]{6}$/i.test(color.value))
const dirty = computed(() => color.value !== (options.value?.current.accent_color ?? '') || logo.value !== options.value?.current.logo)

function setDesign(value: Design) {
  color.value = value.accent_color ?? ''
  logo.value = value.logo
  error.value = ''
}

async function load() {
  busy.value = true
  try {
    options.value = (await api.get<ApiResponse<Options>>(path, { query })).data
    setDesign(options.value.current)
  } catch {
    error.value = 'error'
  } finally {
    busy.value = false
  }
}

onMounted(load)
watch([options, design, locale, retry], (_, __, cleanup) => {
  saved.value = false
  preview.value = ''
  error.value = ''
  if (!options.value || !valid.value) return
  const controller = new AbortController()
  const timer = setTimeout(async () => {
    try {
      const result = await api.post<ApiResponse<string>>(`${path}/preview`, design.value, {
        query: { ...query, locale: locale.value }, signal: controller.signal, errorToast: false
      })
      if (!controller.signal.aborted) preview.value = emailPreview(result.data)
    } catch (problem) {
      if (controller.signal.aborted) return
      error.value = (problem as { status?: number }).status === 422 ? 'invalidLogo' : 'error'
    }
  }, 250)
  cleanup(() => {
    clearTimeout(timer)
    controller.abort()
  })
})

async function selectLogo(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  saved.value = false
  if (!file.size || file.size > 512 * 1024 || !/\.(png|jpe?g)$/i.test(file.name)) {
    error.value = 'invalidLogo'
    return
  }
  busy.value = true
  try {
    const reader = new FileReader()
    const data = await new Promise<string>((resolve, reject) => {
      reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '')
      reader.onerror = reject
      reader.readAsDataURL(file)
    })
    logo.value = { filename: file.name, data }
  } catch {
    error.value = 'invalidLogo'
  } finally {
    busy.value = false
  }
}

async function save() {
  if (!options.value || !preview.value || !valid.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { data } = await api.put<ApiResponse<Design>>(path, design.value, { query, errorToast: false })
    options.value = { ...options.value, current: data }
    setDesign(data)
    await nextTick()
    saved.value = true
  } catch {
    error.value = 'error'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UCard data-testid="email-branding">
    <template #header>
      <h2 class="flex items-center gap-2 font-semibold text-default">
        <UIcon
          name="i-lucide-palette"
          class="size-5 text-primary-accent"
        />
        {{ label('title') }}
      </h2>
    </template>
    <div
      v-if="options"
      class="grid gap-6 lg:grid-cols-[minmax(16rem,2fr)_minmax(0,3fr)]"
    >
      <fieldset
        :disabled="busy"
        class="min-w-0 space-y-5"
      >
        <p class="text-sm text-muted">
          {{ label('hint') }}
        </p>
        <UButton
          v-if="options.booking"
          variant="outline"
          icon="i-lucide-copy"
          @click="setDesign(options.booking)"
        >
          {{ label('copy') }}
        </UButton>
        <div class="space-y-2">
          <label
            for="email-logo"
            class="block text-sm font-medium"
          >{{ label('logo') }}</label>
          <input
            id="email-logo"
            ref="fileInput"
            type="file"
            accept=".png,.jpg,.jpeg,image/png,image/jpeg"
            hidden
            @change="selectLogo"
          >
          <UButton
            icon="i-lucide-upload"
            variant="outline"
            color="neutral"
            @click="fileInput?.click()"
          >
            {{ label('upload') }}
          </UButton>
          <p class="text-xs text-muted">
            PNG (.png) · JPEG (.jpg, .jpeg) · 512 KiB · 1024 × 1024 px
          </p>
          <UButton
            v-if="logo"
            variant="link"
            color="neutral"
            icon="i-lucide-trash-2"
            @click="logo = null"
          >
            {{ label('remove') }}
          </UButton>
        </div>
        <div class="space-y-2">
          <label
            for="email-accent"
            class="block text-sm font-medium"
          >{{ label('color') }}</label>
          <div class="flex items-center gap-2">
            <input
              type="color"
              :aria-label="label('color')"
              :value="valid && color ? color : '#2563eb'"
              class="size-9 cursor-pointer rounded border border-default"
              @input="color = ($event.target as HTMLInputElement).value"
            >
            <UInput
              id="email-accent"
              v-model.trim="color"
              dir="ltr"
              placeholder="#2563eb"
              class="w-32"
              :aria-invalid="!valid"
            />
            <UButton
              v-if="color"
              icon="i-lucide-x"
              :aria-label="label('removeColor')"
              color="neutral"
              variant="ghost"
              @click="color = ''"
            />
          </div>
          <p
            v-if="!valid"
            role="alert"
            class="text-sm text-error"
          >
            {{ label('invalidColor') }}
          </p>
        </div>
        <div class="flex flex-wrap gap-2">
          <UButton
            icon="i-lucide-save"
            color="primary"
            :disabled="!dirty || !preview || !valid || busy || !!error"
            @click="save"
          >
            {{ t('common.save') }}
          </UButton>
          <UButton
            color="neutral"
            variant="outline"
            @click="setDesign({ accent_color: null, logo: null })"
          >
            {{ label('reset') }}
          </UButton>
        </div>
        <p
          v-if="saved"
          role="status"
          class="text-sm text-success"
        >
          {{ label('saved') }}
        </p>
      </fieldset>
      <div class="min-w-0 space-y-2">
        <h3 class="text-sm font-medium">
          {{ label('preview') }}
        </h3>
        <iframe
          v-if="preview"
          :title="label('preview')"
          :srcdoc="preview"
          sandbox=""
          referrerpolicy="no-referrer"
          class="h-[39rem] w-full rounded-lg border border-default bg-white"
        />
        <USkeleton
          v-else-if="valid && !error"
          class="h-[39rem] w-full"
        />
      </div>
    </div>
    <USkeleton
      v-else-if="busy"
      class="h-32 w-full"
    />
    <div
      v-if="error"
      role="alert"
      class="mt-3 flex items-center gap-2 text-sm text-error"
    >
      {{ label(error) }}
      <UButton
        v-if="error === 'error'"
        variant="link"
        @click="options ? retry++ : load()"
      >
        {{ label('retry') }}
      </UButton>
    </div>
  </UCard>
</template>
