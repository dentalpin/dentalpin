/**
 * usePerformedToast - success toast shown after a treatment is recorded as
 * performed straight from the odontogram (walk-in visit, no plan; #1612).
 *
 * Offers "Ir a cobrar" when the user may read payments. The odontogram never
 * imports the payments module: the action is a plain route into the patient's
 * Administration > Payments tab (owned by the patients module), and
 * `can(PERMISSIONS.payments.recordRead)` is false when that module is not
 * installed/active (`usePermissions().moduleActive`), so no dead button shows.
 */
import { PERMISSIONS } from '~~/app/config/permissions'

export function usePerformedToast() {
  const toast = useToast()
  const router = useRouter()
  const { t } = useI18n()
  const { can } = usePermissions()

  function collectRoute(patientId: string): string {
    return `/patients/${patientId}?tab=administration&adminMode=payments`
  }

  function show(opts: {
    title: string
    patientId: string
    /** Extra actions (e.g. Undo) shown before "Ir a cobrar". */
    actions?: Array<{ label: string, onClick: () => void }>
  }) {
    const actions = [...(opts.actions ?? [])]
    if (can(PERMISSIONS.payments.recordRead)) {
      actions.push({
        label: t('odontogram.performed.collect'),
        onClick: () => { void router.push(collectRoute(opts.patientId)) }
      })
    }
    toast.add({
      title: opts.title,
      description: t('odontogram.performed.recorded'),
      color: 'success',
      duration: 8000,
      actions
    })
  }

  return { show, collectRoute }
}
