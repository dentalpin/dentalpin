import { mountSuspended } from '@nuxt/test-utils/runtime'
import { describe, expect, it } from 'vitest'
import type { ToothTreatmentView } from '~~/app/types'
import SurfaceSelectorPopup from '#module-layers/odontogram/frontend/components/odontogram/SurfaceSelectorPopup.vue'
import ToothDualView from '#module-layers/odontogram/frontend/components/odontogram/ToothDualView.vue'
import {
  getOcclusalPath,
  getOcclusalSurfaceCenter,
  getToothTransform
} from '#module-layers/odontogram/frontend/components/odontogram/ToothSVGPaths'

/** Count vertices in an M/L/.../Z polygon path (coordinate pairs). */
function vertexCount(path: string): number {
  return (path.match(/-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?/g) ?? []).length
}

interface Point { x: number, y: number }

/** Sample every M/L/C/Q segment so curve extremes are included in the bounds. */
function samplePath(path: string): Point[] {
  const tokens = path.match(/[MCLQZ]|-?\d+(?:\.\d+)?/g) ?? []
  const points: Point[] = []
  let index = 0
  let command = ''
  let current: Point = { x: 0, y: 0 }
  let start: Point = current
  const number = () => Number(tokens[index++])

  while (index < tokens.length) {
    const token = tokens[index]!
    if (/^[MCLQZ]$/.test(token)) {
      command = token
      index += 1
      continue
    }
    if (command === 'M' || command === 'L') {
      current = { x: number(), y: number() }
      if (command === 'M') start = current
      points.push(current)
    } else if (command === 'C') {
      const control1 = { x: number(), y: number() }
      const control2 = { x: number(), y: number() }
      const target = { x: number(), y: number() }
      for (let step = 0; step <= 32; step++) {
        const t = step / 32
        const mt = 1 - t
        points.push({
          x: mt ** 3 * current.x + 3 * mt * mt * t * control1.x + 3 * mt * t * t * control2.x + t ** 3 * target.x,
          y: mt ** 3 * current.y + 3 * mt * mt * t * control1.y + 3 * mt * t * t * control2.y + t ** 3 * target.y
        })
      }
      current = target
    } else if (command === 'Q') {
      const control = { x: number(), y: number() }
      const target = { x: number(), y: number() }
      for (let step = 0; step <= 32; step++) {
        const t = step / 32
        const mt = 1 - t
        points.push({
          x: mt * mt * current.x + 2 * mt * t * control.x + t * t * target.x,
          y: mt * mt * current.y + 2 * mt * t * control.y + t * t * target.y
        })
      }
      current = target
    } else if (command === 'Z') {
      points.push(start)
      current = start
      index += 1
    } else {
      index += 1
    }
  }
  return points
}

function bounds(points: Point[]) {
  return {
    minX: Math.min(...points.map(p => p.x)),
    minY: Math.min(...points.map(p => p.y)),
    maxX: Math.max(...points.map(p => p.x)),
    maxY: Math.max(...points.map(p => p.y))
  }
}

/** Apply the tooth's quadrant CSS mirror (`getToothTransform`) inside the 50×50 occlusal viewBox. */
function applyQuadrantMirror(point: Point, toothNumber: number): Point {
  const transform = getToothTransform(toothNumber)
  return {
    x: transform.includes('scaleX(-1)') ? 50 - point.x : point.x,
    y: transform.includes('scaleY(-1)') ? 50 - point.y : point.y
  }
}

function centroid(points: Point[]): Point {
  const sum = points.reduce(
    (acc, p) => ({ x: acc.x + p.x, y: acc.y + p.y }),
    { x: 0, y: 0 }
  )
  return { x: sum.x / points.length, y: sum.y / points.length }
}

describe('getOcclusalPath', () => {
  it('returns category-specific outlines for incisor, canine, premolar, and molar', () => {
    const incisor = getOcclusalPath(11).outline
    const canine = getOcclusalPath(13).outline
    const premolar = getOcclusalPath(14).outline
    const molar = getOcclusalPath(16).outline

    expect(incisor).not.toBe(canine)
    expect(canine).not.toBe(premolar)
    expect(premolar).not.toBe(molar)
    expect(incisor).not.toBe(molar)
  })

  it('exposes all five standard surface paths per tooth', () => {
    const surfaces = getOcclusalPath(26).surfaces
    expect(Object.keys(surfaces).sort()).toEqual(['D', 'L', 'M', 'O', 'V'])
    for (const path of Object.values(surfaces)) {
      expect(path.startsWith('M ')).toBe(true)
    }
  })

  it('builds each surface as a closed quad (4 vertices)', () => {
    for (const tooth of [11, 13, 14, 16]) {
      const surfaces = getOcclusalPath(tooth).surfaces
      for (const [name, path] of Object.entries(surfaces)) {
        expect(vertexCount(path), `${tooth} surface ${name}`).toBe(4)
        expect(path.trim().endsWith('Z')).toBe(true)
      }
    }
  })

  it('over-sizes the outer quad so each surface band encloses the outline bounding box', () => {
    for (const tooth of [11, 13, 14, 16]) {
      const { outline, surfaces } = getOcclusalPath(tooth)
      const outlineBounds = bounds(samplePath(outline))
      const surfaceBounds = bounds(Object.values(surfaces).flatMap(samplePath))
      // Outer corners extend past the silhouette (callers clip fills to outline),
      // so the incisal, cervical and lateral bands are fillable and clickable.
      expect(surfaceBounds.minX, `${tooth} minX`).toBeLessThanOrEqual(outlineBounds.minX)
      expect(surfaceBounds.minY, `${tooth} minY`).toBeLessThanOrEqual(outlineBounds.minY)
      expect(surfaceBounds.maxX, `${tooth} maxX`).toBeGreaterThanOrEqual(outlineBounds.maxX)
      expect(surfaceBounds.maxY, `${tooth} maxY`).toBeGreaterThanOrEqual(outlineBounds.maxY)
    }
  })

  it('places mesial (M) toward the midline and distal (D) away after quadrant mirror (#1707)', () => {
    // Right quadrants (Q1, Q4, Q5, Q8) sit on the left half of the chart → midline is on the right (x > 25).
    for (const tooth of [16, 46, 11, 13, 14, 55, 85]) {
      const mCenter = applyQuadrantMirror(getOcclusalSurfaceCenter(tooth, 'M'), tooth)
      const dCenter = applyQuadrantMirror(getOcclusalSurfaceCenter(tooth, 'D'), tooth)
      expect(mCenter.x, `tooth ${tooth} M center`).toBeGreaterThan(25)
      expect(dCenter.x, `tooth ${tooth} D center`).toBeLessThan(25)

      const { surfaces } = getOcclusalPath(tooth)
      const mSectorCenter = centroid(samplePath(surfaces.M!).map(p => applyQuadrantMirror(p, tooth)))
      const dSectorCenter = centroid(samplePath(surfaces.D!).map(p => applyQuadrantMirror(p, tooth)))
      expect(mSectorCenter.x, `tooth ${tooth} M sector`).toBeGreaterThan(25)
      expect(dSectorCenter.x, `tooth ${tooth} D sector`).toBeLessThan(25)
    }

    // Left quadrants (Q2, Q3, Q6, Q7) sit on the right half of the chart → midline is on the left (x < 25).
    for (const tooth of [26, 36, 21, 23, 24, 65, 75]) {
      const mCenter = applyQuadrantMirror(getOcclusalSurfaceCenter(tooth, 'M'), tooth)
      const dCenter = applyQuadrantMirror(getOcclusalSurfaceCenter(tooth, 'D'), tooth)
      expect(mCenter.x, `tooth ${tooth} M center`).toBeLessThan(25)
      expect(dCenter.x, `tooth ${tooth} D center`).toBeGreaterThan(25)

      const { surfaces } = getOcclusalPath(tooth)
      const mSectorCenter = centroid(samplePath(surfaces.M!).map(p => applyQuadrantMirror(p, tooth)))
      const dSectorCenter = centroid(samplePath(surfaces.D!).map(p => applyQuadrantMirror(p, tooth)))
      expect(mSectorCenter.x, `tooth ${tooth} M sector`).toBeLessThan(25)
      expect(dSectorCenter.x, `tooth ${tooth} D sector`).toBeGreaterThan(25)
    }
  })

  it('keeps vestibular (V) outward and lingual (L) inward after quadrant mirror', () => {
    for (const tooth of [16, 26, 55, 65]) {
      const vCenter = applyQuadrantMirror(getOcclusalSurfaceCenter(tooth, 'V'), tooth)
      const lCenter = applyQuadrantMirror(getOcclusalSurfaceCenter(tooth, 'L'), tooth)
      expect(vCenter.y, `upper tooth ${tooth} V center`).toBeLessThan(25)
      expect(lCenter.y, `upper tooth ${tooth} L center`).toBeGreaterThan(25)
    }

    for (const tooth of [46, 36, 85, 75]) {
      const vCenter = applyQuadrantMirror(getOcclusalSurfaceCenter(tooth, 'V'), tooth)
      const lCenter = applyQuadrantMirror(getOcclusalSurfaceCenter(tooth, 'L'), tooth)
      expect(vCenter.y, `lower tooth ${tooth} V center`).toBeGreaterThan(25)
      expect(lCenter.y, `lower tooth ${tooth} L center`).toBeLessThan(25)
    }
  })
})

function applySvgGroupTransform(point: Point, transform: string): Point {
  const flipX = transform.includes('scale(-1, 1)') || transform.includes('scale(-1, -1)')
  const flipY = transform.includes('scale(1, -1)') || transform.includes('scale(-1, -1)')
  return {
    x: flipX ? 50 - point.x : point.x,
    y: flipY ? 50 - point.y : point.y
  }
}

function makeSurfaceTreatment(toothNumber: number, treatmentType: string, surfaces: ToothTreatmentView['surfaces']): ToothTreatmentView {
  return {
    id: `view-${toothNumber}-${treatmentType}`,
    treatment_id: `tr-${toothNumber}-${treatmentType}`,
    tooth_number: toothNumber,
    treatment_type: treatmentType,
    clinical_type: treatmentType,
    surfaces,
    role: null,
    status: 'existing',
    recorded_at: '2026-01-01T00:00:00Z',
    notes: null,
    source_module: 'odontogram',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    is_multi: false,
    teeth_count: 1
  }
}

describe('Occlusal M/D coherence across SurfaceSelectorPopup and ToothDualView (#1707)', () => {
  const cases = [
    { tooth: 16, mesialOnRight: true },
    { tooth: 46, mesialOnRight: true },
    { tooth: 26, mesialOnRight: false },
    { tooth: 36, mesialOnRight: false }
  ] as const

  it.each(cases)('SurfaceSelectorPopup places M label and clickable M sector toward midline on tooth $tooth', async ({ tooth, mesialOnRight }) => {
    const wrapper = await mountSuspended(SurfaceSelectorPopup, {
      props: {
        open: true,
        toothNumber: tooth,
        treatmentType: 'filling_composite',
        status: 'existing'
      },
      global: {
        stubs: {
          UModal: { template: '<div><slot name="header" /><slot name="body" /><slot name="footer" /></div>' },
          UButton: true,
          UIcon: true
        }
      }
    })

    const labels = Object.fromEntries(
      wrapper.findAll('text').map(el => [
        el.text().trim(),
        { x: Number(el.attributes('x')), y: Number(el.attributes('y')) }
      ])
    )
    expect(labels.M, `tooth ${tooth} M label`).toBeDefined()
    expect(labels.D, `tooth ${tooth} D label`).toBeDefined()
    if (mesialOnRight) {
      expect(labels.M!.x).toBeGreaterThan(25)
      expect(labels.D!.x).toBeLessThan(25)
    } else {
      expect(labels.M!.x).toBeLessThan(25)
      expect(labels.D!.x).toBeGreaterThan(25)
    }

    // Verify clicking the sector located on the midline side selects M.
    const groupTransform = wrapper.find('.tooth-svg > g').attributes('transform') ?? ''
    const surfacePaths = wrapper.findAll('path.surface-path')
    expect(surfacePaths).toHaveLength(5)
    const midlinePath = surfacePaths.find((pathEl) => {
      const c = centroid(samplePath(pathEl.attributes('d') ?? '').map(p => applySvgGroupTransform(p, groupTransform)))
      return mesialOnRight ? c.x > 30 : c.x < 20
    })
    expect(midlinePath, `tooth ${tooth} midline clickable sector`).toBeDefined()
    await midlinePath!.trigger('click')
    const selectedBadges = wrapper.findAll('.summary-badge').map(b => b.text().trim())
    expect(selectedBadges.some(text => text.startsWith('M -'))).toBe(true)
  })

  it.each(cases)('ToothDualView paints M fill and M dot toward midline on tooth $tooth', async ({ tooth, mesialOnRight }) => {
    const wrapper = await mountSuspended(ToothDualView, {
      props: {
        toothNumber: tooth,
        generalCondition: 'healthy',
        showLateral: false,
        treatments: [
          makeSurfaceTreatment(tooth, 'filling_composite', ['M']),
          makeSurfaceTreatment(tooth, 'incipient_caries', ['M'])
        ]
      }
    })

    const svgStyle = wrapper.find('svg.occlusal-view').attributes('style') ?? ''
    const flipX = svgStyle.includes('scaleX(-1)')
    const mapX = (x: number) => (flipX ? 50 - x : x)

    const fillPath = wrapper.find('path.treatment-surface-overlay')
    expect(fillPath.exists()).toBe(true)
    const fillCenterX = centroid(samplePath(fillPath.attributes('d') ?? '')).x
    const renderedFillX = mapX(fillCenterX)

    const dot = wrapper.find('circle.treatment-dot-overlay')
    expect(dot.exists()).toBe(true)
    const renderedDotX = mapX(Number(dot.attributes('cx')))

    if (mesialOnRight) {
      expect(renderedFillX, `tooth ${tooth} painted M fill`).toBeGreaterThan(25)
      expect(renderedDotX, `tooth ${tooth} painted M dot`).toBeGreaterThan(25)
    } else {
      expect(renderedFillX, `tooth ${tooth} painted M fill`).toBeLessThan(25)
      expect(renderedDotX, `tooth ${tooth} painted M dot`).toBeLessThan(25)
    }
  })
})
