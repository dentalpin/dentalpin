import {
  DIAGNOSTIC_CATEGORIES,
  OCCLUSAL_VISUALIZATION,
  getCategoryForTreatment,
  normalizeTreatmentType
} from '~~/app/config/odontogramConstants'

export interface OcclusalOverlaySortable {
  id: string
  treatment_type: string
  status: string
  recorded_at?: string | null
  performed_at?: string | null
  created_at?: string | null
}

/**
 * Paint-layer rank (lower = painted first / underneath, higher = painted last / on top):
 *  0 — planned solid fills (never cover an existing pathology or restoration)
 *  1 — existing / performed solid fills (ordered clinically by time, then restoration over pathology)
 *  2 — outline markers (e.g. sealant) — always above solid fills
 *  3 — dot markers (e.g. incipient caries, pigmentation) — always above solid fills and outlines
 */
function getOverlayLayerRank(treatment: Pick<OcclusalOverlaySortable, 'treatment_type' | 'status'>): number {
  const normalized = normalizeTreatmentType(treatment.treatment_type)
  const vizType = OCCLUSAL_VISUALIZATION[normalized]?.type ?? 'solid_fill'

  if (vizType === 'dot') return 3
  if (vizType === 'outline') return 2
  return treatment.status === 'planned' ? 0 : 1
}

/**
 * Pathology (diagnostic category, e.g. caries) paints before restorations on identical
 * timestamps so a restoration recorded at the same instant wins over the pathology.
 */
function isPathologyTreatment(treatmentType: string): boolean {
  const category = getCategoryForTreatment(treatmentType)
  return category !== null && DIAGNOSTIC_CATEGORIES.includes(category)
}

interface ParsedTimestamp {
  ms: number
  subMs: number
}

function parseTimestamp(value: string | null | undefined): ParsedTimestamp | null {
  if (!value) return null
  const ms = Date.parse(value)
  if (!Number.isFinite(ms)) return null
  const fracMatch = /\.(\d+)/.exec(value)
  const subMsStr = fracMatch?.[1]?.slice(3, 9) ?? ''
  const subMs = subMsStr ? Number(subMsStr.padEnd(6, '0')) : 0
  return { ms, subMs }
}

function compareTimestamps(a: string | null | undefined, b: string | null | undefined): number {
  const pa = parseTimestamp(a)
  const pb = parseTimestamp(b)
  if (pa === null && pb === null) return 0
  if (pa === null) return -1
  if (pb === null) return 1
  if (pa.ms !== pb.ms) return pa.ms - pb.ms
  return pa.subMs - pb.subMs
}

function compareIds(a: string, b: string): number {
  if (a === b) return 0
  return a < b ? -1 : 1
}

/**
 * Deterministically sort occlusal surface overlays into SVG paint order
 * (first = underneath, last = on top), independent of API / array order.
 *
 * Rules (occlusal view only):
 *  1. Planned solid fills paint below existing / performed solid fills.
 *  2. Existing / performed solid fills sort by clinical time (`performed_at ?? recorded_at`),
 *     then `created_at`.
 *     - Earlier caries + later (or same-time) restoration -> restoration on top.
 *     - Earlier restoration + later caries (secondary caries) -> caries on top.
 *  3. On identical timestamps, pathology paints before restoration so the restoration wins
 *     regardless of `id`.
 *  4. Final tie-breaker: `id` ascending.
 *  5. `outline` (sealant) and `dot` (incipient caries, pigmentation) markers always paint
 *     after solid fills so they are never hidden.
 */
export function sortOcclusalOverlays<T extends OcclusalOverlaySortable>(
  treatments: readonly T[]
): T[] {
  return [...treatments].sort((a, b) => {
    const layerDiff = getOverlayLayerRank(a) - getOverlayLayerRank(b)
    if (layerDiff !== 0) return layerDiff

    const statusA = a.status === 'planned' ? 0 : 1
    const statusB = b.status === 'planned' ? 0 : 1
    if (statusA !== statusB) return statusA - statusB

    const clinicalDiff = compareTimestamps(
      a.performed_at || a.recorded_at,
      b.performed_at || b.recorded_at
    )
    if (clinicalDiff !== 0) return clinicalDiff

    const createdDiff = compareTimestamps(a.created_at, b.created_at)
    if (createdDiff !== 0) return createdDiff

    // Identical timestamps: pathology (0) paints before restoration (1),
    // so the restoration wins regardless of UUID / id ordering.
    const roleA = isPathologyTreatment(a.treatment_type) ? 0 : 1
    const roleB = isPathologyTreatment(b.treatment_type) ? 0 : 1
    if (roleA !== roleB) return roleA - roleB

    return compareIds(a.id, b.id)
  })
}
