import type { PatientAlert } from '~~/app/types'

type Translate = (key: string, params?: Record<string, unknown>) => string

/**
 * Label of a computed patient alert in the UI language (#1676).
 *
 * The API's ``title`` is a Spanish fallback, so the label is built from
 * ``type`` + ``params``. A systemic disease is the clinic's own text and
 * is shown as entered; an unknown type, or a response without
 * ``params``, falls back to ``title``.
 */
export function patientAlertTitle(alert: PatientAlert, t: Translate): string {
  const params = alert.params
  if (!params) return alert.title
  const prefix = 'patients.alerts.types'
  switch (alert.type) {
    case 'allergy':
      return params.name ? t(`${prefix}.allergy`, { name: params.name }) : alert.title
    case 'pregnancy':
      return params.week
        ? t(`${prefix}.pregnancyWeek`, { week: params.week })
        : t(`${prefix}.pregnancy`)
    case 'lactating':
      return t(`${prefix}.lactating`)
    case 'anticoagulant':
      return params.medication
        ? t(`${prefix}.anticoagulantMedication`, { medication: params.medication })
        : t(`${prefix}.anticoagulant`)
    case 'anesthesia_reaction':
      return t(`${prefix}.anesthesiaReaction`)
    default:
      return alert.title
  }
}
