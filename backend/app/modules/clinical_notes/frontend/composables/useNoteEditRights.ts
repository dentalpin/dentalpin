import { PERMISSIONS } from '~~/app/config/permissions'

/**
 * Who may edit or delete a clinical note, mirroring the backend rule in
 * ``NoteService.update`` / ``soft_delete``: the caller needs
 * ``clinical_notes.notes.write`` and must be the note's author or an
 * admin (#1403). ``isAdmin`` is the frontend's admin signal
 * (``usePermissions``); only the admin role holds it by default.
 *
 * ``canEditNote`` answers only the permission question; surfaces add
 * their own conditions (``readonly``, entry source, …) on top.
 */
export function useNoteEditRights() {
  const { can, isAdmin } = usePermissions()
  const { user } = useAuth()

  function canEditNote(authorId: string | null | undefined): boolean {
    if (!can(PERMISSIONS.clinicalNotes.write)) return false
    if (isAdmin.value) return true
    return !!authorId && authorId === user.value?.id
  }

  return { canEditNote }
}
