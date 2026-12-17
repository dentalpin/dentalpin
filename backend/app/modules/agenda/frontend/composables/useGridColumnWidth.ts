import type { ComputedRef, Ref } from 'vue'

/**
 * Track the width of each day/professional column inside a calendar grid
 * container so overlap layout can enforce a minimum card width.
 */
export function useGridColumnWidth(
  containerRef: Ref<HTMLElement | null>,
  columnCount: ComputedRef<number> | Ref<number>,
  gutterWidthPx: number,
  fallbackColumnWidthPx: number
) {
  const containerWidth = ref(0)
  let observer: ResizeObserver | null = null

  function measure(): void {
    const el = containerRef.value
    if (!el) return
    const width = el.clientWidth || el.offsetWidth || 0
    if (width > 0) containerWidth.value = width
  }

  function attach(el: HTMLElement | null): void {
    if (observer) {
      observer.disconnect()
      observer = null
    }
    if (!el) return
    measure()
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver((entries) => {
        const entryWidth = entries[0]?.contentRect.width
        if (entryWidth && entryWidth > 0) {
          containerWidth.value = entryWidth
        } else {
          measure()
        }
      })
      observer.observe(el)
    }
  }

  watch(containerRef, (el) => {
    attach(el)
  }, { immediate: true, flush: 'post' })

  onMounted(() => {
    measure()
  })

  onBeforeUnmount(() => {
    if (observer) {
      observer.disconnect()
      observer = null
    }
  })

  const columnWidthPx = computed(() => {
    const count = columnCount.value
    if (count <= 0) return fallbackColumnWidthPx
    if (containerWidth.value <= gutterWidthPx) return fallbackColumnWidthPx
    return (containerWidth.value - gutterWidthPx) / count
  })

  return {
    containerWidth,
    columnWidthPx,
    measure
  }
}
