<script setup lang="ts">
import type { ApiResponse, PaginatedResponse } from '~~/app/types'
import { errorDetail, errorMessage, errorStatus } from '~~/app/utils/error'
import { intlLocale } from '~~/app/utils/intlLocale'
import { clinicDateTime, clinicInstant } from '../../utils/acceptTime'

definePageMeta({ middleware: ['auth'] })

type BookingStatus = 'pending_confirmation' | 'confirmed' | 'accepted' | 'rejected' | 'expired'
type StatusFilter = 'pending' | 'accepted' | 'rejected' | 'expired'
const STATUS_FILTERS: StatusFilter[] = ['pending', 'accepted', 'rejected', 'expired']
interface BookingRequest {
  id: string
  status: BookingStatus
  start_time: string
  end_time: string
  contact_name: string | null
  contact_first_name?: string | null
  contact_last_name?: string | null
  professional_id?: string | null
  existing_patient?: boolean | null
  comment?: string | null
  contact_email: string | null
  contact_phone: string | null
  reason: string
  reason_name_es?: string
  reason_name_en?: string
  default_duration_minutes: number
  decided_at?: string | null
  decided_by_name?: string | null
  rejection_message?: string | null
  appointment_id?: string | null
  appointment_start_time?: string | null
  source?: 'web' | 'phone' | 'chat' | 'other'
  replaces_appointment_id?: string | null
  replaces_start_time?: string | null
  patient_id?: string | null
}
interface IntegrationState { has_secret: boolean, endpoint_path: string, secret: string | null }
interface Resource { id: string, first_name?: string, last_name?: string, name?: string, is_active?: boolean }
interface PatientChoice { id: string, first_name: string, last_name: string, phone?: string | null, email?: string | null, date_of_birth?: string | null, match_reason?: 'email' | 'phone' | 'name' }

const { t, locale } = useI18n()
const { can } = usePermissions()
const { currentClinic } = useClinic()
const api = useApi()
const dataBus = useDataBus()
if (!can('online_booking.read')) await navigateTo('/')
const canWrite = computed(() => can('online_booking.write'))
const canSettings = computed(() => can('online_booking.settings'))
const settingsOpen = ref(false)
const settingsLoading = ref(false)
const settingsReady = ref(false)
const settingsError = ref('')
const weekdays = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'] as const
type Weekday = typeof weekdays[number]
type LimitKey = `latest_start_${Weekday}_minutes`
type Limits = Record<LimitKey, number | null>
const limitKey = (day: Weekday): LimitKey => `latest_start_${day}_minutes`
const limits = ref<Limits>({} as Limits)
const savedLimits = ref<Limits>({} as Limits)
const limitsLoaded = ref(false)
const timeLabel = (minutes: number) => `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`
function timeOptions(day: Weekday) {
  const step = Number(settingsData.value.slot_minutes)
  const values = new Set<number>()
  if (Number.isInteger(step) && step > 0) for (let n = 0; n < 1440; n += step) values.add(n)
  const current = limits.value[limitKey(day)]
  if (current != null) values.add(current)
  return [{ label: t('onlineBooking.latestStart.unlimited'), value: '' }, ...[...values].sort((a, b) => a - b).map(n => ({ label: timeLabel(n), value: String(n) }))]
}
interface VisitReason { id: string, name_es: string, name_en: string, duration_minutes: number, active: boolean, buffer_before: number, buffer_after: number, daily_limit: number | null, weekly_limit: number | null }
interface SettingsForm { require_email_confirmation: boolean, confirmation_minutes: number, enabled: boolean, public_url: string, professional_id: string, slot_minutes: number, window_days: number, min_notice_minutes: number, daily_limit: number | null, weekly_limit: number | null, active_patient_limit: number | null, redirect_url: string, privacy_url: string, staff_emails: string[], embed_origins: string[], ask_existing_patient: boolean, allow_comment: boolean, manage_links_enabled: boolean, manage_min_notice_hours: number, reasons: VisitReason[], accent_color: string, title_es: string, intro_es: string, title_en: string, intro_en: string, first_visit_minutes: number | null, checkup_minutes: number | null }
const settingsData = ref<SettingsForm>({ require_email_confirmation: true, confirmation_minutes: 10, enabled: false, public_url: '', professional_id: '', slot_minutes: 30, window_days: 30, min_notice_minutes: 60, daily_limit: null, weekly_limit: null, active_patient_limit: null, redirect_url: '', privacy_url: '', staff_emails: [], embed_origins: [], ask_existing_patient: false, allow_comment: false, manage_links_enabled: false, manage_min_notice_hours: 24, reasons: [], first_visit_minutes: null, checkup_minutes: null, accent_color: '', title_es: '', intro_es: '', title_en: '', intro_en: '' })
const manageLinksSigningConfigured = ref(true)
const embedOriginsText = computed({
  get: () => settingsData.value.embed_origins.join('\n'),
  set: (value: string) => { settingsData.value.embed_origins = value.split('\n').map(line => line.trim()).filter(Boolean) }
})
const pageAddress = computed(() => currentClinic.value?.id ? `${useRequestURL().origin}/p/booking/${currentClinic.value.id}` : '')
const noticeUnit = ref(1)
const noticeValue = computed({
  get: () => settingsData.value.min_notice_minutes / noticeUnit.value,
  set: (value: number) => { settingsData.value.min_notice_minutes = Number(value) * noticeUnit.value }
})
const logoFile = ref<File | null>(null)
const logoInput = ref<HTMLInputElement | null>(null)
const logoPreview = ref('')
const savedLogoUrl = ref('')
const logoIncludesName = ref(false)
const logoIncludesNameInitial = ref(false)
const logoSettingLoaded = ref(false)
const hasLogo = computed(() => Boolean(logoPreview.value || savedLogoUrl.value))
const canEditLogoIncludesName = computed(() => hasLogo.value && logoSettingLoaded.value)
const runtimeConfig = useRuntimeConfig()
// Entry for trusted integrations (phone assistant, chat): per-clinic signing secret, shown once.
const INTEGRATION_URL = '/api/v1/online_booking/settings/integration'
const integration = ref<IntegrationState | null>(null)
const integrationSecret = ref('')
const integrationBusy = ref(false)
const integrationAddress = computed(() => integration.value ? `${runtimeConfig.public.apiBaseUrl || useRequestURL().origin}${integration.value.endpoint_path}` : '')
async function loadIntegration() {
  integrationSecret.value = ''
  try {
    integration.value = (await api.get<ApiResponse<IntegrationState>>(INTEGRATION_URL, { errorToast: false })).data
  } catch {
    integration.value = null
  }
}
async function generateIntegrationSecret() {
  if (integration.value?.has_secret && !window.confirm(t('onlineBooking.integration.rotateConfirm'))) return
  integrationBusy.value = true
  settingsError.value = ''
  try {
    const state = (await api.post<ApiResponse<IntegrationState>>(`${INTEGRATION_URL}/secret`, {}, { errorToast: false })).data
    integrationSecret.value = state.secret || ''
    integration.value = { ...state, secret: null }
  } catch (error) {
    settingsError.value = errorStatus(error) === 409 ? t('onlineBooking.integration.saveFirst') : t('onlineBooking.settingsError')
  } finally {
    integrationBusy.value = false
  }
}
async function revokeIntegrationSecret() {
  if (!window.confirm(t('onlineBooking.integration.revokeConfirm'))) return
  integrationBusy.value = true
  settingsError.value = ''
  try {
    integration.value = (await api.del<ApiResponse<IntegrationState>>(`${INTEGRATION_URL}/secret`)).data
    integrationSecret.value = ''
  } catch {
    settingsError.value = t('onlineBooking.settingsError')
  } finally {
    integrationBusy.value = false
  }
}
function copyText(value: string) {
  void navigator.clipboard?.writeText(value)
  success.value = t('onlineBooking.integration.copied')
}
async function loadSavedLogo() {
  if (savedLogoUrl.value) URL.revokeObjectURL(savedLogoUrl.value)
  savedLogoUrl.value = ''
  const response = await fetch(`${runtimeConfig.public.apiBaseUrl}/api/v1/online_booking/settings/logo`, {
    credentials: 'include', headers: { 'X-Clinic-ID': currentClinic.value?.id || '' }
  })
  if (response.ok) savedLogoUrl.value = URL.createObjectURL(await response.blob())
}
onUnmounted(() => {
  if (logoPreview.value) URL.revokeObjectURL(logoPreview.value)
  if (savedLogoUrl.value) URL.revokeObjectURL(savedLogoUrl.value)
})

function addReason() {
  settingsData.value.reasons.push({ id: `r_${crypto.randomUUID().replaceAll('-', '').slice(0, 24)}`, name_es: '', name_en: '', duration_minutes: 30, active: true, buffer_before: 0, buffer_after: 0, daily_limit: null, weekly_limit: null })
}
function moveReason(index: number, delta: number) {
  const list = settingsData.value.reasons
  const target = index + delta
  if (target < 0 || target >= list.length) return
  ;[list[index], list[target]] = [list[target]!, list[index]!]
}
function chooseLogo(event: Event) {
  if (logoPreview.value) URL.revokeObjectURL(logoPreview.value)
  logoFile.value = (event.target as HTMLInputElement).files?.[0] || null
  logoPreview.value = logoFile.value && logoFile.value.size <= 512 * 1024 && ['image/png', 'image/jpeg', 'image/webp'].includes(logoFile.value.type) ? URL.createObjectURL(logoFile.value) : ''
}
async function removeLogo() {
  try {
    await api.del('/api/v1/online_booking/settings/logo')
    logoFile.value = null
    if (logoPreview.value) URL.revokeObjectURL(logoPreview.value)
    logoPreview.value = ''
    if (savedLogoUrl.value) URL.revokeObjectURL(savedLogoUrl.value)
    savedLogoUrl.value = ''
    logoIncludesName.value = false
    success.value = t('onlineBooking.logoRemoved')
  } catch {
    settingsError.value = t('onlineBooking.settingsError')
  }
}
async function logoBase64(file: File): Promise<string> {
  return await new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('Read failed'))
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '')
    reader.readAsDataURL(file)
  })
}
async function openSettings() {
  settingsOpen.value = true
  settingsReady.value = false
  settingsError.value = ''
  logoIncludesName.value = false
  logoIncludesNameInitial.value = false
  logoSettingLoaded.value = false
  try {
    const [{ manage_links_signing_configured: canSign = true, ...received }, staff, registry] = await Promise.all([
      api.get<{ data: SettingsForm & { manage_links_signing_configured?: boolean } }>('/api/v1/online_booking/settings').then(response => response.data),
      api.get<{ data: Resource[] }>('/api/v1/auth/professionals').then(response => response.data),
      api.get<ApiResponse<{ values?: Partial<Limits> & { logo_includes_name?: boolean } }>>('/api/v1/settings/online_booking', { errorToast: false }).then(response => response.data).catch(() => null)
    ])
    manageLinksSigningConfigured.value = canSign
    professionals.value = staff
    const loadedLimits = {} as Limits
    for (const day of weekdays) loadedLimits[limitKey(day)] = registry?.values?.[limitKey(day)] ?? null
    limits.value = { ...loadedLimits }
    savedLimits.value = { ...loadedLimits }
    limitsLoaded.value = !!registry?.values
    if (typeof registry?.values?.logo_includes_name === 'boolean') {
      logoSettingLoaded.value = true
      logoIncludesName.value = registry.values.logo_includes_name
      logoIncludesNameInitial.value = registry.values.logo_includes_name
    }
    settingsReady.value = true
    void loadSavedLogo().catch(() => {})
    void loadIntegration()
    settingsData.value = { ...received, staff_emails: received.staff_emails || [], redirect_url: received.redirect_url || '', privacy_url: received.privacy_url || '', embed_origins: received.embed_origins || [], public_url: received.public_url || '', professional_id: received.professional_id || '', accent_color: received.accent_color || '', title_es: received.title_es || '', intro_es: received.intro_es || '', title_en: received.title_en || '', intro_en: received.intro_en || '' }
  } catch {
    settingsError.value = t('onlineBooking.settingsError')
  }
}
function settingsValidationError(error: unknown): string {
  const details = (error as { data?: { detail?: unknown } })?.data?.detail
  if (!Array.isArray(details)) return errorDetail(error) ?? t('onlineBooking.settingsError')
  const labels: Record<string, string> = {
    enabled: 'enabled', professional_id: 'assignedProfessional', public_url: 'publicUrl',
    accent_color: 'accentColor', title_es: 'titleEs', title_en: 'titleEn', intro_es: 'introEs', intro_en: 'introEn',
    slot_minutes: 'slotInterval', first_visit_minutes: 'reasonDuration', checkup_minutes: 'reasonDuration',
    require_email_confirmation: 'requireEmailConfirmation', confirmation_minutes: 'confirmationMinutes',
    window_days: 'windowDays', min_notice_minutes: 'minimumNotice', daily_limit: 'perDay',
    weekly_limit: 'perWeek', active_patient_limit: 'perPatient', redirect_url: 'redirect', privacy_url: 'privacyUrl',
    staff_emails: 'staffEmails', embed_origins: 'embedOrigins', ask_existing_patient: 'askExisting', allow_comment: 'allowComment',
    manage_links_enabled: 'manageLinks', manage_min_notice_hours: 'manageNoticeHours',
    reasons: 'visitReasons', id: 'visitReasons', name_es: 'nameEs', name_en: 'nameEn',
    duration_minutes: 'reasonDuration', active: 'reasonActive', buffer_before: 'bufferBefore', buffer_after: 'bufferAfter'
  }
  const issues = details.flatMap((issue: { loc?: unknown, msg?: unknown }) => {
    if (!Array.isArray(issue.loc)) return []
    const key = [...issue.loc].reverse().find(part => typeof part === 'string' && part !== 'body')
    if (!key) return []
    const field = labels[key] ? t(`onlineBooking.${labels[key]}`) : key
    const index = issue.loc.find(part => typeof part === 'number')
    const name = typeof index === 'number' ? `${field} (${index + 1})` : field
    return [typeof issue.msg === 'string' ? `${name}: ${issue.msg.replace(/^Value error, /, '')}` : name]
  })
  return issues.length ? issues.join('; ') : t('onlineBooking.settingsError')
}

async function saveSettings() {
  if (!settingsReady.value) return
  settingsLoading.value = true
  settingsError.value = ''
  try {
    if (logoFile.value && (logoFile.value.size > 512 * 1024 || !['image/png', 'image/jpeg', 'image/webp'].includes(logoFile.value.type))) {
      settingsError.value = t('onlineBooking.logoLimit')
      return
    }
    const data = { ...settingsData.value, reasons: settingsData.value.reasons.map(reason => ({
      ...reason,
      daily_limit: reason.daily_limit || null,
      weekly_limit: reason.weekly_limit || null
    })) }
    for (const key of ['daily_limit', 'weekly_limit', 'active_patient_limit'] as const) if (!data[key]) data[key] = null
    for (const key of ['accent_color', 'title_es', 'intro_es', 'title_en', 'intro_en', 'public_url', 'professional_id', 'redirect_url', 'privacy_url'] as const) if (data[key] === '') (data as unknown as Record<string, unknown>)[key] = null
    data.staff_emails = [...new Set(data.staff_emails.map(email => email.trim().toLowerCase()).filter(Boolean))]
    const shouldPatchLogoSetting = logoSettingLoaded.value
    const nextLogoIncludesName = logoIncludesName.value
    const changed: Partial<Limits> & { logo_includes_name?: boolean } = {}
    for (const day of weekdays) {
      const key = limitKey(day)
      if (limits.value[key] !== savedLimits.value[key]) changed[key] = limits.value[key]
    }
    await api.put('/api/v1/online_booking/settings', data, { errorToast: false })
    if (logoFile.value) {
      await api.put('/api/v1/online_booking/settings/logo', { filename: logoFile.value.name, data: await logoBase64(logoFile.value) })
      logoFile.value = null
      if (logoPreview.value) URL.revokeObjectURL(logoPreview.value)
      logoPreview.value = ''
    }
    if (shouldPatchLogoSetting && nextLogoIncludesName !== logoIncludesNameInitial.value) changed.logo_includes_name = nextLogoIncludesName
    if (Object.keys(changed).length) {
      await api.patch('/api/v1/settings/online_booking', { values: changed }, { errorToast: false })
      savedLimits.value = { ...limits.value }
      logoIncludesNameInitial.value = nextLogoIncludesName
    }
    settingsOpen.value = false
    success.value = t('onlineBooking.settingsSaved')
  } catch (error) {
    settingsError.value = errorStatus(error) === 422 ? settingsValidationError(error) : t('onlineBooking.settingsError')
  } finally {
    settingsLoading.value = false
  }
}
const canAccept = computed(() => canWrite.value && can('agenda.appointments.write') && can('patients.write'))
const items = ref<BookingRequest[]>([])
const page = ref(1)
const statusFilter = ref<StatusFilter>('pending')
const isHistory = computed(() => statusFilter.value !== 'pending')
const hasMore = ref(false)
const success = ref('')
const loading = ref(true)
const loadError = ref('')
const selected = ref<BookingRequest | null>(null)
const action = ref<'accept' | 'reject' | null>(null)
const patientMode = ref<'existing' | 'new'>('existing')
const patientQuery = ref('')
const patientResults = ref<PatientChoice[]>([])
const patient = ref<PatientChoice | null>(null)
const patientLoading = ref(false)
const searched = ref(false)
const patientError = ref('')
const firstName = ref('')
const lastName = ref('')
const email = ref('')
const phone = ref('')
const professionalId = ref('')
const cabinetId = ref('__none__')
const duration = ref(30)
const acceptDate = ref('')
const acceptTime = ref('')
const professionals = ref<Resource[]>([])
const cabinets = ref<Resource[]>([])
const message = ref('')
const saving = ref(false)
const formError = ref('')
let searchVersion = 0

// Requests that only carry a full contact name: everything before the last space is the first name.
function splitContactName(fullName: string) {
  const words = fullName.trim().split(/\s+/).filter(Boolean)
  if (words.length < 2) return { first: words[0] ?? '', last: '' }
  return { first: words.slice(0, -1).join(' '), last: words[words.length - 1]! }
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const response = await api.get<PaginatedResponse<BookingRequest>>('/api/v1/online_booking/requests', { errorToast: false, query: isHistory.value ? { page: page.value, status: statusFilter.value } : { page: page.value } })
    items.value = response.data
    hasMore.value = response.page * response.page_size < response.total
  } catch {
    loadError.value = t('onlineBooking.loadError')
  } finally {
    loading.value = false
  }
}

function clinicZone() {
  return currentClinic.value?.timezone || 'UTC'
}

function isPastRequestedSlot(row: BookingRequest): boolean {
  return row.status === 'confirmed' && Date.parse(row.start_time) <= Date.now()
}

// The slot reception types, as an instant; null while the fields are incomplete.
const chosenStart = computed(() => clinicInstant(acceptDate.value, acceptTime.value, clinicZone()))
// Sent when it differs from the requested slot (#1614) or the requested slot has passed (#1630).
const startChanged = computed(() => {
  if (!selected.value || !chosenStart.value) return false
  return Date.parse(chosenStart.value) !== Date.parse(selected.value.start_time)
})

function open(row: BookingRequest, mode: 'accept' | 'reject') {
  success.value = ''
  selected.value = row
  action.value = mode
  patientMode.value = 'existing'
  // A change request already carries the patient (signed link): no search needed.
  patient.value = row.replaces_appointment_id && row.patient_id
    ? { id: row.patient_id, first_name: row.contact_first_name || '', last_name: row.contact_last_name || '', email: row.contact_email, phone: row.contact_phone }
    : null
  patientQuery.value = (row.contact_name || '').trim()
  patientResults.value = []
  patientError.value = ''
  searched.value = false
  const names = splitContactName(row.contact_name || '')
  firstName.value = row.contact_first_name || names.first
  lastName.value = row.contact_last_name || names.last
  email.value = row.contact_email || ''
  phone.value = row.contact_phone || ''
  duration.value = row.default_duration_minutes || Math.round((Date.parse(row.end_time) - Date.parse(row.start_time)) / 60000)
  if (isPastRequestedSlot(row)) {
    acceptDate.value = ''
    acceptTime.value = ''
  } else {
    const slot = clinicDateTime(row.start_time, clinicZone())
    acceptDate.value = slot.date
    acceptTime.value = slot.time
  }
  professionalId.value = ''
  cabinetId.value = '__none__'
  message.value = ''
  formError.value = ''
  searchVersion++
  if (mode === 'accept') void nextTick(() => prepareAcceptance(row))
}

async function prepareAcceptance(row: BookingRequest) {
  const version = ++searchVersion
  const [staff, rooms, matches] = await Promise.allSettled([
    api.get<ApiResponse<Resource[]>>('/api/v1/auth/professionals'),
    api.get<ApiResponse<Resource[]>>('/api/v1/agenda/cabinets'),
    api.get<ApiResponse<PatientChoice[]>>(`/api/v1/online_booking/requests/${row.id}/patient-suggestions`, { errorToast: false })
  ])
  if (selected.value?.id !== row.id || action.value !== 'accept') return
  professionals.value = staff.status === 'fulfilled' ? staff.value.data : []
  if (!professionalId.value && row.professional_id && professionals.value.some(p => p.id === row.professional_id)) professionalId.value = row.professional_id
  cabinets.value = rooms.status === 'fulfilled' ? rooms.value.data.filter(room => room.is_active !== false) : []
  if (staff.status === 'rejected' || rooms.status === 'rejected') formError.value = t('onlineBooking.resourcesRequired')
  if (version !== searchVersion) return
  patientResults.value = matches.status === 'fulfilled' ? matches.value.data : []
  searched.value = true
  if (matches.status === 'rejected') patientError.value = t('onlineBooking.searchError')
}

function close() {
  if (saving.value) return
  selected.value = null
  action.value = null
  searchVersion++
}

// Calendar of free times for the chosen professional (reception picks the new slot).
const freeSlots = ref<string[]>([])
const slotsLoading = ref(false)
const calendarMonth = ref('')
let slotsVersion = 0

async function loadFreeSlots() {
  const row = selected.value
  if (action.value !== 'accept' || !row || !professionalId.value || !calendarMonth.value || !Number(duration.value)) {
    freeSlots.value = []
    return
  }
  const version = ++slotsVersion
  slotsLoading.value = true
  try {
    const params = new URLSearchParams({ professional_id: professionalId.value, from_day: calendarMonth.value, days: '42', duration_minutes: String(Math.min(480, Math.max(5, Number(duration.value)))) })
    if (cabinetId.value !== '__none__') params.set('cabinet_id', cabinetId.value)
    const result = await api.get<ApiResponse<{ slots: string[] }>>(`/api/v1/online_booking/requests/${row.id}/free-slots?${params}`, { errorToast: false })
    if (version === slotsVersion) freeSlots.value = result.data.slots
  } catch {
    if (version === slotsVersion) freeSlots.value = []
  } finally {
    if (version === slotsVersion) slotsLoading.value = false
  }
}
watch([() => selected.value?.id, action, professionalId, cabinetId, duration, calendarMonth], () => {
  void loadFreeSlots()
})
function pickFromCalendar(value: { date: string, time: string }) {
  acceptDate.value = value.date
  acceptTime.value = value.time
}

watch(patientQuery, () => {
  searchVersion++
  patientResults.value = []
  patientLoading.value = false
  patientError.value = ''
  searched.value = false
})

async function searchPatients() {
  const query = patientQuery.value.trim()
  if (query.length < 2) return
  const version = ++searchVersion
  patientLoading.value = true
  patientError.value = ''
  patientResults.value = []
  try {
    const result = await api.get<PaginatedResponse<PatientChoice>>(`/api/v1/patients?search=${encodeURIComponent(query)}&page_size=10`, { errorToast: false })
    if (version === searchVersion) {
      patientResults.value = result.data
      searched.value = true
    }
  } catch {
    if (version === searchVersion) patientError.value = t('onlineBooking.searchError')
  } finally {
    if (version === searchVersion) patientLoading.value = false
  }
}

async function submit() {
  if (!selected.value || !action.value || saving.value) return
  if (action.value === 'accept' && patientMode.value === 'existing' && !patient.value) {
    formError.value = t('onlineBooking.selectPatient')
    return
  }
  if (action.value === 'accept' && patientMode.value === 'new' && (!firstName.value.trim() || !lastName.value.trim())) {
    formError.value = t('onlineBooking.nameRequired')
    return
  }
  if (action.value === 'accept' && (!professionalId.value || duration.value < 5 || duration.value > 480)) {
    formError.value = t('onlineBooking.resourcesRequired')
    return
  }
  const requestedPassed = isPastRequestedSlot(selected.value)
  if (action.value === 'accept' && !chosenStart.value) {
    formError.value = requestedPassed ? t('onlineBooking.newTimeRequired') : t('onlineBooking.resourcesRequired')
    return
  }
  if (action.value === 'accept' && (startChanged.value || requestedPassed) && Date.parse(chosenStart.value!) <= Date.now()) {
    formError.value = t('onlineBooking.startInPast')
    return
  }
  if (action.value === 'reject' && !message.value.trim()) {
    formError.value = t('onlineBooking.messageRequired')
    return
  }
  saving.value = true
  formError.value = ''
  try {
    const id = selected.value.id
    if (action.value === 'accept') {
      const resources = { professional_id: professionalId.value, cabinet_id: cabinetId.value === '__none__' ? null : cabinetId.value, duration_minutes: Number(duration.value), ...(startChanged.value || requestedPassed ? { start_time: chosenStart.value } : {}) }
      const body = patientMode.value === 'existing'
        ? { patient_id: patient.value!.id, ...resources }
        : { first_name: firstName.value.trim(), last_name: lastName.value.trim(), email: email.value.trim() || null, phone: phone.value.trim() || null, ...resources }
      await api.post(`/api/v1/online_booking/requests/${id}/accept`, body, { errorToast: false })
    } else {
      await api.post(`/api/v1/online_booking/requests/${id}/reject`, { message: message.value.trim() }, { errorToast: false })
    }
    dataBus.publish('online_booking')
    success.value = action.value === 'accept' ? t('onlineBooking.accepted') : t('onlineBooking.rejected')
    selected.value = null
    action.value = null
    await load()
  } catch (error) {
    formError.value = errorStatus(error) === 409 ? t('onlineBooking.conflict') : errorMessage(error, t('onlineBooking.actionError'))
  } finally {
    saving.value = false
  }
}

function selectFilter(value: StatusFilter) {
  if (value === statusFilter.value) return
  statusFilter.value = value
  page.value = 1
  selected.value = null
  action.value = null
  success.value = ''
  void load()
}

// The agenda opens an appointment through /appointments?highlight=<id>&date=<day>.
function appointmentLink(row: BookingRequest) {
  const day = new Intl.DateTimeFormat('en-CA', { timeZone: currentClinic.value?.timezone || 'UTC' }).format(new Date(row.appointment_start_time || row.start_time))
  return `/appointments?highlight=${row.appointment_id}&date=${day}`
}

function changePage(delta: number) {
  page.value += delta
  selected.value = null
  action.value = null
  void load()
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(intlLocale(locale.value), {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: currentClinic.value?.timezone || 'UTC'
  }).format(new Date(value))
}
onMounted(load)
</script>

<template>
  <div class="container mx-auto max-w-6xl space-y-6 p-4">
    <header class="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 class="text-h1">
          {{ t('onlineBooking.title') }}
        </h1>
        <p class="mt-1 text-sm text-muted">
          {{ t('onlineBooking.subtitle') }}
        </p>
      </div>
      <div class="flex gap-2">
        <UButton
          v-if="canSettings"
          variant="outline"
          icon="i-lucide-settings"
          @click="openSettings"
        >
          {{ t('onlineBooking.settingsTitle') }}
        </UButton>
        <UButton
          icon="i-lucide-refresh-cw"
          variant="outline"
          :loading="loading"
          @click="load"
        >
          {{ t('onlineBooking.refresh') }}
        </UButton>
      </div>
    </header>
    <section
      v-if="settingsOpen"
      class="space-y-4 rounded-lg border border-default p-4"
    >
      <h2 class="font-semibold">
        {{ t('onlineBooking.settingsTitle') }}
      </h2>
      <p class="text-sm text-muted">
        {{ t('onlineBooking.settingsHint') }}
      </p>
      <div
        v-if="settingsReady"
        class="space-y-4"
      >
        <section
          v-if="limitsLoaded"
          class="space-y-3 rounded-lg border border-default p-4"
        >
          <h3 class="font-semibold">
            {{ t('onlineBooking.latestStart.title') }}
          </h3>
          <p class="text-sm text-muted">
            {{ t('onlineBooking.latestStart.help') }}
          </p>
          <div
            v-for="day in weekdays"
            :key="day"
            class="grid items-center gap-2 sm:grid-cols-2"
          >
            <label
              :for="`latest-start-${day}`"
              class="text-sm font-medium"
            >{{ t(`onlineBooking.latestStart.days.${day}`) }}</label>
            <select
              :id="`latest-start-${day}`"
              :value="limits[limitKey(day)] == null ? '' : String(limits[limitKey(day)])"
              class="w-full rounded-md border border-default bg-default px-3 py-2 text-sm"
              @change="limits[limitKey(day)] = ($event.target as HTMLSelectElement).value === '' ? null : Number(($event.target as HTMLSelectElement).value)"
            >
              <option
                v-for="option in timeOptions(day)"
                :key="option.value"
                :value="option.value"
              >
                {{ option.label }}
              </option>
            </select>
          </div>
          <p class="text-sm text-muted">
            {{ t('onlineBooking.latestStart.example') }}
          </p>
        </section>
        <h3 class="font-semibold">
          {{ t('onlineBooking.rules') }}
        </h3>
        <label class="flex items-center gap-2"><input
          v-model="settingsData.enabled"
          type="checkbox"
        > {{ t('onlineBooking.enabled') }}</label>
        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField :label="t('onlineBooking.publicUrl')">
            <UInput
              v-model="settingsData.public_url"
              type="url"
              class="w-full"
            />
          </UFormField>
          <UFormField :label="t('onlineBooking.privacyUrl')">
            <UInput
              v-model="settingsData.privacy_url"
              type="url"
              class="w-full"
            />
          </UFormField>
          <fieldset class="space-y-2 sm:col-span-2">
            <legend class="text-sm font-medium">
              {{ t('onlineBooking.staffEmails') }}
            </legend>
            <p class="text-sm text-muted">
              {{ t('onlineBooking.staffEmailsHelp') }}
            </p>
            <div
              v-for="(_, index) in settingsData.staff_emails"
              :key="index"
              class="flex gap-2"
            >
              <UInput
                v-model="settingsData.staff_emails[index]"
                type="email"
                :aria-label="t('onlineBooking.staffEmails') + ' ' + (index + 1)"
                class="flex-1"
              />
              <UButton
                icon="i-lucide-trash-2"
                color="neutral"
                variant="ghost"
                :aria-label="t('onlineBooking.removeEmail') + ' ' + (index + 1)"
                @click="settingsData.staff_emails.splice(index, 1)"
              />
            </div>
            <UButton
              icon="i-lucide-plus"
              variant="outline"
              :disabled="settingsData.staff_emails.length >= 10"
              @click="settingsData.staff_emails.push('')"
            >
              {{ t('onlineBooking.addEmail') }}
            </UButton>
          </fieldset>
          <UFormField :label="t('onlineBooking.embedOrigins')">
            <UTextarea
              v-model="embedOriginsText"
              :rows="2"
              placeholder="https://www.example.com"
              class="w-full"
            />
          </UFormField>
          <p
            v-if="pageAddress"
            class="text-sm text-muted sm:col-span-2"
          >
            {{ t('onlineBooking.pageAddress') }}: <code data-testid="page-address">{{ pageAddress }}</code>
          </p>
          <UFormField :label="t('onlineBooking.assignedProfessional')">
            <USelect
              v-model="settingsData.professional_id"
              :items="professionals.map(p => ({ label: `${p.first_name} ${p.last_name}`, value: p.id }))"
              class="w-full"
            />
          </UFormField>
          <UFormField :label="t('onlineBooking.slotInterval')">
            <UInput
              v-model.number="settingsData.slot_minutes"
              type="number"
              :min="5"
              :max="480"
              class="w-full"
            />
          </UFormField>
          <label class="flex items-center gap-2">
            <input
              v-model="settingsData.require_email_confirmation"
              type="checkbox"
              data-testid="booking-require-email"
            >
            {{ t('onlineBooking.requireEmailConfirmation') }}
          </label>
          <UFormField
            v-if="settingsData.require_email_confirmation"
            :label="t('onlineBooking.confirmationMinutes')"
          >
            <UInput
              v-model.number="settingsData.confirmation_minutes"
              type="number"
              :min="10"
              :max="1440"
              class="w-full"
              data-testid="booking-confirmation-minutes"
            />
          </UFormField>
          <UFormField :label="t('onlineBooking.windowDays')">
            <UInput
              v-model.number="settingsData.window_days"
              type="number"
              :min="1"
              :max="365"
              class="w-full"
            />
          </UFormField>
          <UFormField :label="t('onlineBooking.minimumNotice')">
            <UInput
              v-model.number="noticeValue"
              type="number"
              :min="0"
              :max="525600"
              class="w-full"
            />
            <select
              v-model.number="noticeUnit"
              class="rounded border p-2"
            >
              <option :value="1">
                {{ t('onlineBooking.minutes') }}
              </option><option :value="60">
                {{ t('onlineBooking.hours') }}
              </option><option :value="1440">
                {{ t('onlineBooking.days') }}
              </option>
            </select>
          </UFormField>
          <UFormField
            v-for="key in (['daily_limit', 'weekly_limit', 'active_patient_limit'] as const)"
            :key="key"
            :label="t(`onlineBooking.${key === 'daily_limit' ? 'perDay' : key === 'weekly_limit' ? 'perWeek' : 'perPatient'}`)"
          >
            <UInput
              v-model.number="settingsData[key]"
              type="number"
              min="1"
            />
          </UFormField>
          <UFormField :label="t('onlineBooking.redirect')">
            <UInput
              v-model="settingsData.redirect_url"
              type="url"
            />
          </UFormField>
          <label><input
            v-model="settingsData.ask_existing_patient"
            type="checkbox"
          > {{ t('onlineBooking.askExisting') }}</label>
          <label><input
            v-model="settingsData.allow_comment"
            type="checkbox"
          > {{ t('onlineBooking.allowComment') }}</label>
          <label><input
            v-model="settingsData.manage_links_enabled"
            type="checkbox"
          > {{ t('onlineBooking.manageLinks') }}</label>
          <UFormField
            v-if="settingsData.manage_links_enabled"
            :label="t('onlineBooking.manageNoticeHours')"
            :help="t('onlineBooking.manageLinksHelp')"
          >
            <UInput
              v-model.number="settingsData.manage_min_notice_hours"
              type="number"
              min="0"
              max="720"
            />
          </UFormField>
          <UAlert
            v-if="settingsData.manage_links_enabled && !manageLinksSigningConfigured"
            color="warning"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            class="sm:col-span-2"
            data-testid="manage-links-secret-warning"
            :title="t('onlineBooking.manageLinksSecretMissingTitle')"
            :description="t('onlineBooking.manageLinksSecretMissing')"
          />
        </div>
        <p class="text-sm text-muted">
          {{ t('onlineBooking.scheduleExceptions') }}
        </p>
        <div class="flex items-center justify-between">
          <h3 class="font-semibold">
            {{ t('onlineBooking.visitReasons') }}
          </h3><UButton
            variant="outline"
            @click="addReason"
          >
            {{ t('onlineBooking.addReason') }}
          </UButton>
        </div>
        <div
          v-for="(reason, index) in settingsData.reasons"
          :key="reason.id"
          class="grid items-end gap-2 border-b border-default pb-3 sm:grid-cols-5"
        >
          <UFormField :label="t('onlineBooking.nameEs')">
            <UInput
              v-model="reason.name_es"
              maxlength="80"
            />
          </UFormField>
          <UFormField :label="t('onlineBooking.nameEn')">
            <UInput
              v-model="reason.name_en"
              maxlength="80"
            />
          </UFormField>
          <UFormField :label="t('onlineBooking.reasonDuration')">
            <UInput
              v-model.number="reason.duration_minutes"
              type="number"
              :min="5"
              :max="480"
            />
          </UFormField>
          <UFormField
            v-for="key in (['buffer_before', 'buffer_after', 'daily_limit', 'weekly_limit'] as const)"
            :key="key"
            :label="t(`onlineBooking.${key === 'buffer_before' ? 'bufferBefore' : key === 'buffer_after' ? 'bufferAfter' : key === 'daily_limit' ? 'perDay' : 'perWeek'}`)"
          >
            <UInput
              v-model.number="reason[key]"
              type="number"
              min="0"
            />
          </UFormField>
          <label class="flex gap-2"><input
            v-model="reason.active"
            type="checkbox"
          > {{ t('onlineBooking.reasonActive') }}</label>
          <div class="flex gap-1">
            <UButton
              variant="outline"
              :disabled="index === 0"
              :aria-label="t('onlineBooking.moveUp')"
              @click="moveReason(index, -1)"
            >
              ↑
            </UButton><UButton
              variant="outline"
              :disabled="index === settingsData.reasons.length - 1"
              :aria-label="t('onlineBooking.moveDown')"
              @click="moveReason(index, 1)"
            >
              ↓
            </UButton>
          </div>
        </div>
        <a
          v-if="settingsData.public_url"
          :href="settingsData.public_url"
          target="_blank"
          rel="noopener noreferrer"
          class="text-primary underline"
        >{{ t('onlineBooking.previewPage') }}</a>
        <fieldset
          v-if="integration"
          class="space-y-2"
          data-testid="integration-settings"
        >
          <legend class="font-semibold">
            {{ t('onlineBooking.integration.title') }}
          </legend>
          <p class="text-sm text-muted">
            {{ t('onlineBooking.integration.help') }}
          </p>
          <p class="text-sm">
            <UBadge
              :color="integration.has_secret ? 'success' : 'neutral'"
              variant="subtle"
            >
              {{ t(integration.has_secret ? 'onlineBooking.integration.active' : 'onlineBooking.integration.inactive') }}
            </UBadge>
          </p>
          <p class="break-all text-sm text-muted">
            {{ t('onlineBooking.integration.endpoint') }}: <code data-testid="integration-address">{{ integrationAddress }}</code>
          </p>
          <div
            v-if="integrationSecret"
            class="space-y-2 rounded-md bg-elevated p-3"
          >
            <p class="text-sm">
              {{ t('onlineBooking.integration.secretShownOnce') }}
            </p>
            <div class="flex flex-wrap items-center gap-2">
              <UInput
                :model-value="integrationSecret"
                readonly
                :aria-label="t('onlineBooking.integration.secret')"
                data-testid="integration-secret"
                class="min-w-0 flex-1 font-mono"
              />
              <UButton
                icon="i-lucide-copy"
                variant="outline"
                @click="copyText(integrationSecret)"
              >
                {{ t('onlineBooking.integration.copy') }}
              </UButton>
            </div>
          </div>
          <div class="flex flex-wrap gap-2">
            <UButton
              variant="outline"
              icon="i-lucide-key-round"
              :loading="integrationBusy"
              data-testid="integration-generate"
              @click="generateIntegrationSecret"
            >
              {{ t(integration.has_secret ? 'onlineBooking.integration.rotate' : 'onlineBooking.integration.generate') }}
            </UButton>
            <UButton
              v-if="integration.has_secret"
              variant="outline"
              color="neutral"
              :disabled="integrationBusy"
              @click="revokeIntegrationSecret"
            >
              {{ t('onlineBooking.integration.revoke') }}
            </UButton>
          </div>
        </fieldset>
      </div>
      <div class="grid gap-3 sm:grid-cols-2">
        <h3 class="font-semibold sm:col-span-2">
          {{ t('onlineBooking.appearance') }}
        </h3>
        <UFormField :label="t('onlineBooking.logo')">
          <input
            ref="logoInput"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            class="sr-only"
            @change="chooseLogo"
          >
          <UButton
            type="button"
            variant="outline"
            icon="i-lucide-upload"
            @click="logoInput?.click()"
          >
            {{ t('onlineBooking.logoUpload') }}
          </UButton>
          <span
            v-if="logoFile"
            class="ml-2 text-sm"
          >{{ logoFile.name }}</span>
          <img
            v-if="logoPreview"
            :src="logoPreview"
            :alt="t('onlineBooking.logo')"
            class="mt-3 max-h-24 max-w-48 rounded border p-2 object-contain"
          >
          <img
            v-else-if="savedLogoUrl"
            :src="savedLogoUrl"
            :alt="t('onlineBooking.logo')"
            class="mt-3 max-h-24 max-w-48 rounded border p-2 object-contain"
          >
          <p class="text-xs text-muted">
            {{ t('onlineBooking.logoLimit') }}
          </p><UButton
            variant="link"
            @click="removeLogo"
          >
            {{ t('onlineBooking.removeLogo') }}
          </UButton>
          <div class="mt-2 space-y-1">
            <label
              class="flex items-center gap-2 text-sm"
              :class="{ 'opacity-60': !canEditLogoIncludesName }"
            >
              <input
                v-model="logoIncludesName"
                type="checkbox"
                :disabled="!canEditLogoIncludesName"
                data-testid="booking-logo-includes-name"
              >
              <span>{{ t('onlineBooking.logoIncludesName') }}</span>
            </label>
            <p class="text-xs text-muted">
              {{ t('onlineBooking.logoIncludesNameHelp') }}
            </p>
          </div>
        </UFormField>
        <UFormField :label="t('onlineBooking.accentColor')">
          <input
            type="color"
            :value="settingsData.accent_color || '#127f83'"
            :aria-label="t('onlineBooking.colorPicker')"
            @input="settingsData.accent_color = ($event.target as HTMLInputElement).value"
          >
          <UInput
            v-model="settingsData.accent_color"
            :aria-label="t('onlineBooking.accentColor')"
            placeholder="#127f83"
            class="w-full"
          />
        </UFormField>
        <UFormField :label="t('onlineBooking.titleEs')">
          <UInput
            v-model="settingsData.title_es"
            maxlength="120"
            class="w-full"
          />
        </UFormField>
        <UFormField :label="t('onlineBooking.titleEn')">
          <UInput
            v-model="settingsData.title_en"
            maxlength="120"
            class="w-full"
          />
        </UFormField>
        <UFormField :label="t('onlineBooking.introEs')">
          <UTextarea
            v-model="settingsData.intro_es"
            :maxlength="300"
            class="w-full"
          />
        </UFormField>
        <UFormField :label="t('onlineBooking.introEn')">
          <UTextarea
            v-model="settingsData.intro_en"
            :maxlength="300"
            class="w-full"
          />
        </UFormField>
      </div>
      <p
        v-if="settingsError"
        role="alert"
        class="text-error"
      >
        {{ settingsError }}
      </p>
      <div class="flex gap-2">
        <UButton
          color="primary"
          variant="solid"
          :loading="settingsLoading"
          :disabled="!settingsReady"
          @click="saveSettings"
        >
          {{ t('onlineBooking.saveSettings') }}
        </UButton><UButton
          variant="outline"
          color="neutral"
          @click="settingsOpen = false"
        >
          {{ t('onlineBooking.cancel') }}
        </UButton>
      </div>
    </section>
    <p
      v-if="success"
      role="status"
      class="text-sm text-success"
    >
      {{ success }}
    </p>
    <div
      role="tablist"
      :aria-label="t('onlineBooking.filter.label')"
      class="flex flex-wrap gap-2"
    >
      <UButton
        v-for="value in STATUS_FILTERS"
        :key="value"
        role="tab"
        size="sm"
        :data-testid="`filter-${value}`"
        :aria-selected="statusFilter === value"
        :color="statusFilter === value ? 'primary' : 'neutral'"
        :variant="statusFilter === value ? 'solid' : 'outline'"
        @click="selectFilter(value)"
      >
        {{ t(`onlineBooking.filter.${value}`) }}
      </UButton>
    </div>
    <div
      v-if="loadError"
      role="alert"
      class="rounded-lg border border-error p-4 text-error"
    >
      {{ loadError }}
    </div>
    <div
      v-else-if="loading"
      aria-live="polite"
      class="space-y-3"
    >
      <USkeleton
        v-for="i in 3"
        :key="i"
        class="h-24 w-full"
      />
    </div>
    <div
      v-else-if="!items.length"
      class="rounded-lg border border-default p-8 text-center"
    >
      <h2 class="font-semibold">
        {{ isHistory ? t('onlineBooking.history.emptyTitle') : t('onlineBooking.emptyTitle') }}
      </h2>
      <p class="mt-1 text-sm text-muted">
        {{ isHistory ? t('onlineBooking.history.emptyBody') : t('onlineBooking.emptyBody') }}
      </p>
    </div>
    <section
      v-else
      :aria-label="t('onlineBooking.title')"
      class="divide-y divide-default rounded-lg border border-default"
    >
      <article
        v-for="row in items"
        :key="row.id"
        class="space-y-4 p-4"
      >
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div class="min-w-0 space-y-1">
            <div class="flex flex-wrap items-center gap-2">
              <h2 class="break-words font-semibold">
                {{ row.contact_name || t('onlineBooking.history.contactRemoved') }}
              </h2>
              <UBadge
                :color="row.status === 'confirmed' || row.status === 'accepted' ? 'success' : row.status === 'rejected' ? 'error' : row.status === 'expired' ? 'neutral' : 'warning'"
                variant="subtle"
              >
                {{ t(`onlineBooking.status.${row.status}`) }}
              </UBadge>
              <UBadge
                v-if="row.source && row.source !== 'web'"
                color="info"
                variant="subtle"
                data-testid="source-badge"
              >
                {{ t(`onlineBooking.source.${row.source}`) }}
              </UBadge>
              <UBadge
                v-if="row.replaces_appointment_id"
                color="info"
                variant="subtle"
              >
                {{ t('onlineBooking.changeRequest') }}
              </UBadge>
              <UBadge
                v-if="!isHistory && isPastRequestedSlot(row)"
                color="warning"
                variant="subtle"
                data-testid="past-slot-badge"
              >
                {{ t('onlineBooking.requestedTimePassed') }}
              </UBadge>
            </div>
            <p class="text-sm">
              {{ formatDate(row.appointment_start_time || row.start_time) }} ({{ currentClinic?.timezone || 'UTC' }}) · {{ (locale === 'es' ? row.reason_name_es : row.reason_name_en) || t(`onlineBooking.reason.${row.reason}`) }}
            </p>
            <p
              v-if="row.existing_patient !== null && row.existing_patient !== undefined"
              class="text-sm"
            >
              {{ t('onlineBooking.askExisting') }}: {{ row.existing_patient ? (locale === 'es' ? 'Sí' : 'Yes') : 'No' }}
            </p>
            <p
              v-if="row.replaces_appointment_id"
              class="text-sm text-muted"
            >
              {{ row.replaces_start_time ? t('onlineBooking.replacesAt', { when: formatDate(row.replaces_start_time) }) : t('onlineBooking.replacesGone') }}
            </p>
            <p
              v-if="row.comment"
              class="break-words text-sm"
            >
              {{ row.comment }}
            </p>
            <p
              v-if="row.contact_email || row.contact_phone"
              class="break-all text-sm text-muted"
            >
              {{ row.contact_email }}<span v-if="row.contact_email && row.contact_phone"> · </span><span v-if="row.contact_phone">{{ row.contact_phone }}</span>
            </p>
            <div
              v-if="isHistory"
              class="space-y-1 text-sm"
              data-testid="decision"
            >
              <p v-if="row.decided_at">
                {{ t(`onlineBooking.history.decided.${row.status}`) }}: {{ formatDate(row.decided_at) }}<span v-if="row.decided_by_name"> · {{ t('onlineBooking.history.by') }} {{ row.decided_by_name }}</span>
              </p>
              <p
                v-if="row.rejection_message"
                class="break-words"
              >
                {{ t('onlineBooking.history.rejectionMessage') }}: {{ row.rejection_message }}
              </p>
              <NuxtLink
                v-if="row.appointment_id"
                :to="appointmentLink(row)"
                class="text-primary underline"
                data-testid="appointment-link"
              >
                {{ t('onlineBooking.history.openAppointment') }}
              </NuxtLink>
            </div>
          </div>
          <div
            v-if="canWrite && !isHistory"
            class="flex gap-2"
          >
            <UButton
              size="sm"
              color="primary"
              variant="solid"
              :disabled="row.status !== 'confirmed' || saving || !canAccept"
              :title="!canAccept ? t('onlineBooking.noPermission') : undefined"
              @click="open(row, 'accept')"
            >
              {{ t('onlineBooking.accept') }}
            </UButton>
            <UButton
              size="sm"
              color="neutral"
              variant="outline"
              :disabled="saving"
              @click="open(row, 'reject')"
            >
              {{ t('onlineBooking.reject') }}
            </UButton>
          </div>
        </div>
        <div
          v-if="selected?.id === row.id"
          class="space-y-4 rounded-md bg-elevated p-4"
        >
          <h3 class="font-semibold">
            {{ action === 'accept' ? t('onlineBooking.acceptTitle') : t('onlineBooking.rejectTitle') }}
          </h3>
          <template v-if="action === 'accept'">
            <div class="grid gap-3 sm:grid-cols-3">
              <UFormField
                :label="t('onlineBooking.acceptDate')"
                required
              >
                <UInput
                  v-model="acceptDate"
                  type="date"
                  required
                  class="w-full"
                />
              </UFormField>
              <UFormField
                :label="t('onlineBooking.acceptTime')"
                required
              >
                <UInput
                  v-model="acceptTime"
                  type="time"
                  required
                  class="w-full"
                />
              </UFormField>
              <p
                v-if="startChanged || isPastRequestedSlot(row)"
                class="self-end pb-2 text-sm text-muted"
              >
                {{ t('onlineBooking.requestedSlot', { when: formatDate(row.start_time) }) }}
              </p>
            </div>
            <div class="grid gap-3 sm:grid-cols-3">
              <UFormField
                :label="t('onlineBooking.professional')"
                required
              >
                <USelect
                  v-model="professionalId"
                  :items="professionals.map(p => ({ label: `${p.first_name} ${p.last_name}`, value: p.id }))"
                  class="w-full"
                />
              </UFormField>
              <UFormField :label="t('onlineBooking.cabinet')">
                <USelect
                  v-model="cabinetId"
                  :items="[{ label: t('onlineBooking.noCabinet'), value: '__none__' }, ...cabinets.map(c => ({ label: c.name, value: c.id }))]"
                  class="w-full"
                />
              </UFormField>
              <UFormField
                :label="t('onlineBooking.duration')"
                required
              >
                <UInput
                  v-model.number="duration"
                  type="number"
                  :min="5"
                  :max="480"
                  class="w-full"
                />
              </UFormField>
            </div>
            <div class="space-y-1">
              <p class="text-sm font-medium">
                {{ t('onlineBooking.calendarTitle') }}
              </p>
              <AcceptCalendar
                v-if="professionalId"
                :slots="freeSlots"
                :zone="clinicZone()"
                :date="acceptDate"
                :time="acceptTime"
                :loading="slotsLoading"
                @month="calendarMonth = $event"
                @pick="pickFromCalendar"
              />
              <p
                v-else
                class="text-sm text-muted"
              >
                {{ t('onlineBooking.calendarChooseProfessional') }}
              </p>
            </div>
            <fieldset class="space-y-2">
              <legend class="text-sm font-medium">
                {{ t('onlineBooking.patientChoice') }}
              </legend>
              <div class="flex flex-wrap gap-4 text-sm">
                <label class="flex items-center gap-2"><input
                  v-model="patientMode"
                  type="radio"
                  name="booking-patient-mode"
                  value="existing"
                > {{ t('onlineBooking.existing') }}</label>
                <label class="flex items-center gap-2"><input
                  v-model="patientMode"
                  type="radio"
                  name="booking-patient-mode"
                  value="new"
                > {{ t('onlineBooking.newPatient') }}</label>
              </div>
            </fieldset>
            <div
              v-if="patientMode === 'existing'"
              class="space-y-2"
            >
              <p
                v-if="patient"
                class="text-sm"
              >
                {{ t('onlineBooking.selected') }}: <strong>{{ patient.first_name }} {{ patient.last_name }}</strong> <span
                  v-if="patient.date_of_birth || patient.phone"
                  class="text-muted"
                >{{ [patient.date_of_birth, patient.phone].filter(Boolean).join(' · ') }}</span> <UButton
                  size="xs"
                  variant="link"
                  @click="patient = null"
                >
                  {{ t('onlineBooking.change') }}
                </UButton>
              </p>
              <form
                v-else
                class="space-y-2"
                @submit.prevent="searchPatients"
              >
                <label
                  for="patient-search"
                  class="block text-sm font-medium"
                >{{ t('onlineBooking.searchPatient') }}</label>
                <div class="flex flex-wrap gap-2">
                  <UInput
                    id="patient-search"
                    v-model="patientQuery"
                    :placeholder="t('onlineBooking.searchHint')"
                  /><UButton
                    type="submit"
                    variant="outline"
                    :loading="patientLoading"
                    :disabled="patientQuery.trim().length < 2"
                  >
                    {{ t('onlineBooking.search') }}
                  </UButton>
                </div>
                <p
                  v-if="patientError"
                  role="alert"
                  class="text-sm text-error"
                >
                  {{ patientError }}
                </p>
                <p
                  v-if="searched && !patientResults.length"
                  class="text-sm text-muted"
                >
                  {{ t('onlineBooking.noPatients') }}
                </p>
                <ul
                  v-if="patientResults.length"
                  class="space-y-1"
                >
                  <li
                    v-for="p in patientResults"
                    :key="p.id"
                  >
                    <UButton
                      variant="ghost"
                      color="neutral"
                      @click="patient = p"
                    >
                      {{ p.first_name }} {{ p.last_name }}<span
                        v-if="p.match_reason"
                        class="ml-2 text-muted"
                      >{{ t(`onlineBooking.matchReason.${p.match_reason}`) }}</span><span
                        v-if="p.date_of_birth || p.phone"
                        class="ml-2 text-muted"
                      >{{ [p.date_of_birth, p.phone].filter(Boolean).join(' · ') }}</span>
                    </UButton>
                  </li>
                </ul>
              </form>
            </div>
            <div
              v-else
              class="grid gap-3 sm:grid-cols-2"
            >
              <UFormField
                :label="t('onlineBooking.firstName')"
                required
              >
                <UInput
                  v-model="firstName"
                  class="w-full"
                  maxlength="100"
                />
              </UFormField>
              <UFormField
                :label="t('onlineBooking.lastName')"
                required
              >
                <UInput
                  v-model="lastName"
                  class="w-full"
                  maxlength="100"
                />
              </UFormField>
              <UFormField :label="t('onlineBooking.email')">
                <UInput
                  v-model="email"
                  type="email"
                  class="w-full"
                />
              </UFormField>
              <UFormField :label="t('onlineBooking.phone')">
                <UInput
                  v-model="phone"
                  type="tel"
                  class="w-full"
                  maxlength="20"
                />
              </UFormField>
            </div>
          </template>
          <template v-else>
            <UFormField
              :label="t('onlineBooking.rejectionMessage')"
              required
            >
              <UTextarea
                v-model="message"
                class="w-full"
                :maxlength="500"
                :rows="3"
              />
            </UFormField>
            <p
              v-if="!row.contact_email"
              class="text-sm text-muted"
              data-testid="reject-no-email"
            >
              {{ t('onlineBooking.rejectNoEmail') }}
            </p>
          </template>
          <p
            v-if="formError"
            role="alert"
            class="text-sm text-error"
          >
            {{ formError }}
          </p>
          <div class="flex flex-wrap gap-2">
            <UButton
              color="primary"
              variant="solid"
              :loading="saving"
              @click="submit"
            >
              {{ action === 'accept' ? t('onlineBooking.confirmAccept') : t('onlineBooking.confirmReject') }}
            </UButton><UButton
              color="neutral"
              variant="outline"
              :disabled="saving"
              @click="close"
            >
              {{ t('onlineBooking.cancel') }}
            </UButton>
          </div>
        </div>
      </article>
    </section>
    <nav
      v-if="page > 1 || hasMore"
      :aria-label="t('onlineBooking.pages')"
      class="flex items-center gap-3"
    >
      <UButton
        variant="outline"
        :disabled="page <= 1 || loading"
        @click="changePage(-1)"
      >
        {{ t('onlineBooking.previous') }}
      </UButton>
      <span class="text-sm">{{ t('onlineBooking.page') }} {{ page }}</span>
      <UButton
        variant="outline"
        :disabled="!hasMore || loading"
        @click="changePage(1)"
      >
        {{ t('onlineBooking.next') }}
      </UButton>
    </nav>
  </div>
</template>
