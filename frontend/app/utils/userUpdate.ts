import type { ClinicUser } from '~/composables/useUsers'
import type { UserUpdate } from '~/types'

/** Only send edits, so unchanged legacy values are not validated again. */
export function changedUserFields(user: ClinicUser, form: Required<UserUpdate>): UserUpdate {
  const changed: UserUpdate = {}
  if (form.first_name !== user.first_name) changed.first_name = form.first_name
  if (form.last_name !== user.last_name) changed.last_name = form.last_name
  if (form.email !== user.email) changed.email = form.email
  if (form.role !== user.role) {
    changed.role = form.role
    changed.is_professional = form.is_professional
  } else if (form.is_professional !== user.is_professional) {
    changed.is_professional = form.is_professional
  }
  if (form.is_active !== user.is_active) changed.is_active = form.is_active
  // '' clears the number; an unchanged value is not sent
  if ((form.professional_id ?? '') !== (user.professional_id ?? '')) changed.professional_id = form.professional_id ?? ''
  return changed
}

/** Format FastAPI's validation details without rendering objects or input values. */
export function userValidationDetail(error: unknown): string | undefined {
  if (typeof error !== 'object' || error === null) return undefined
  const detail = (error as { data?: { detail?: unknown } }).data?.detail
  if (typeof detail === 'string') return detail
  if (!Array.isArray(detail)) return undefined
  const messages = detail.flatMap((item: unknown) => {
    if (typeof item !== 'object' || item === null) return []
    const { loc, msg } = item as { loc?: unknown, msg?: unknown }
    if (typeof msg !== 'string') return []
    const field = Array.isArray(loc) ? loc.filter(part => part !== 'body').join('.') : ''
    return [field ? `${field}: ${msg}` : msg]
  })
  return messages.length ? messages.join('; ') : undefined
}
