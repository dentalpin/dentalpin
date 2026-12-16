import type { Ref } from 'vue'
import type { Appointment } from '~~/app/types'

export const HOVER_CARD_DELAY_MS = 300

export interface AnchorRect {
  top: number
  left: number
  width: number
  height: number
}

/**
 * Detect primary-touch / hover-less devices where a hover preview card
 * would interfere with tap-to-open.
 */
export function isTouchOnlyDevice(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false
  }
  return window.matchMedia('(hover: none), (pointer: coarse)').matches
}

/**
 * Shared hover-card timing and dismissal controller for the week and day
 * agenda views:
 * - opens ~300 ms after hovering an appointment card
 * - stays hidden while dragging/resizing
 * - closes immediately on mouse leave or scroll
 * - disabled on touch devices so tap keeps opening the appointment directly
 */
export function useAppointmentHoverCard(options: {
  disabled: Ref<boolean>
  scrollContainerRef?: Ref<HTMLElement | null>
  delayMs?: number
}) {
  const delayMs = options.delayMs ?? HOVER_CARD_DELAY_MS

  const activeAppointment = ref<Appointment | null>(null)
  const anchorRect = ref<AnchorRect | null>(null)
  const isOpen = ref(false)
  const touchDetected = ref(false)

  let hoverTimer: ReturnType<typeof setTimeout> | null = null

  function isTouchBlocked(): boolean {
    return touchDetected.value || isTouchOnlyDevice()
  }

  function clearPendingTimer(): void {
    if (hoverTimer !== null) {
      clearTimeout(hoverTimer)
      hoverTimer = null
    }
  }

  function close(): void {
    clearPendingTimer()
    isOpen.value = false
    activeAppointment.value = null
  }

  function measureElement(el: HTMLElement | null): AnchorRect {
    if (!el || typeof el.getBoundingClientRect !== 'function') {
      return { top: 0, left: 0, width: 0, height: 0 }
    }
    const rect = el.getBoundingClientRect()
    return {
      top: rect.top,
      left: rect.left,
      width: rect.width,
      height: rect.height
    }
  }

  function onCardEnter(appointment: Appointment, event: MouseEvent | PointerEvent): void {
    if (options.disabled.value || isTouchBlocked()) return
    if ('pointerType' in event && event.pointerType === 'touch') {
      touchDetected.value = true
      close()
      return
    }

    const target = event.currentTarget as HTMLElement | null
    clearPendingTimer()

    hoverTimer = setTimeout(() => {
      hoverTimer = null
      if (options.disabled.value || isTouchBlocked()) return
      anchorRect.value = measureElement(target)
      activeAppointment.value = appointment
      isOpen.value = true
    }, delayMs)
  }

  function onCardLeave(): void {
    close()
  }

  function onTouchStart(): void {
    touchDetected.value = true
    close()
  }

  function handleScroll(): void {
    if (hoverTimer !== null || isOpen.value) {
      close()
    }
  }

  watch(options.disabled, (isDisabled) => {
    if (isDisabled) close()
  })

  watch(
    () => options.scrollContainerRef?.value ?? null,
    (el, prevEl) => {
      prevEl?.removeEventListener('scroll', handleScroll)
      el?.addEventListener('scroll', handleScroll, { passive: true })
    },
    { immediate: true }
  )

  onMounted(() => {
    window.addEventListener('scroll', handleScroll, { passive: true, capture: true })
  })

  onBeforeUnmount(() => {
    clearPendingTimer()
    window.removeEventListener('scroll', handleScroll, true)
    options.scrollContainerRef?.value?.removeEventListener('scroll', handleScroll)
  })

  return {
    activeAppointment,
    anchorRect,
    isOpen,
    onCardEnter,
    onCardLeave,
    onTouchStart,
    close
  }
}
