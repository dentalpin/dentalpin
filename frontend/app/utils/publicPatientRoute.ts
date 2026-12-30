// Only patient pages with their own public API belong here. Staff login,
// password setup and the first-run wizard still need the setup check.
const patientRoutes = ['/p/budget', '/p/budget-sign', '/p/consent', '/p/push', '/p/check-in', '/p/booking']

export function isPublicPatientRoute(path: string) {
  return patientRoutes.some(route => path === route || path.startsWith(route + '/'))
}
