/**
 * Photo gallery composable — wraps the photo-aware media endpoints.
 *
 * Responsibilities:
 * - List photos / X-rays for a patient with category / subtype / date filters.
 * - Upload a photo (multipart) with classification metadata.
 * - Pair / unpair before/after photos.
 * - Patch photo classification.
 *
 * URLs returned by the backend (`thumb_url` / `medium_url` / `full_url`) are
 * relative paths under `/api/v1/media/...` — the caller fetches them through
 * the same `useApi` instance so authentication is preserved.
 */

import type {
  ApiResponse,
  Document,
  MediaCategory,
  MediaKind,
  PaginatedResponse,
  PhotoMetadataUpdate
} from '~~/app/types'

interface PhotoFilters {
  media_kind?: MediaKind
  media_category?: MediaCategory
  media_subtype?: string
  captured_from?: string
  captured_to?: string
  pair_status?: 'all' | 'paired' | 'unpaired'
  page?: number
  page_size?: number
}

interface PhotoUploadInput {
  file: File
  title: string
  media_kind?: MediaKind
  media_category?: MediaCategory
  media_subtype?: string
  captured_at?: string
  paired_document_id?: string
  description?: string
}

export function usePhotos() {
  const api = useApi()
  const { t } = useI18n()
  const toast = useToast()

  const photos = ref<Document[]>([])
  const total = ref(0)
  const loading = ref(false)
  const loadingMore = ref(false)
  const uploading = ref(false)

  // Only the newest request may write `photos`: a "load more" still in
  // flight when a filter changes must not append to the new list.
  let requestSeq = 0

  async function requestPage(
    patientId: string,
    filters: PhotoFilters
  ): Promise<PaginatedResponse<Document>> {
    const params = new URLSearchParams()
    if (filters.media_kind) params.append('media_kind', filters.media_kind)
    if (filters.media_category) params.append('media_category', filters.media_category)
    if (filters.media_subtype) params.append('media_subtype', filters.media_subtype)
    if (filters.captured_from) params.append('captured_from', filters.captured_from)
    if (filters.captured_to) params.append('captured_to', filters.captured_to)
    if (filters.pair_status) params.append('pair_status', filters.pair_status)
    params.append('page', String(filters.page ?? 1))
    params.append('page_size', String(filters.page_size ?? 40))

    return api.get<PaginatedResponse<Document>>(
      `/api/v1/media/patients/${patientId}/photos?${params}`,
      { errorToast: false }
    )
  }

  function reportFetchError(error: unknown) {
    console.error('Error fetching photos:', error)
    toast.add({
      title: t('common.error'),
      description: t('photoGallery.fetchError'),
      color: 'error'
    })
  }

  /**
   * Load one page. By default it replaces `photos`; with `append` it adds
   * the page to the photos already loaded (the gallery's "load more").
   * Returns true when the page was applied.
   */
  async function fetchPhotos(
    patientId: string,
    filters: PhotoFilters = {},
    options: { append?: boolean } = {}
  ): Promise<boolean> {
    const seq = ++requestSeq
    // A newer request supersedes the flags of the one it replaces.
    loading.value = !options.append
    loadingMore.value = !!options.append
    try {
      const response = await requestPage(patientId, filters)
      if (seq !== requestSeq) return false
      if (options.append) {
        // Offset paging: an upload between two pages shifts the next page
        // by one, so skip rows already shown.
        const seen = new Set(photos.value.map(p => p.id))
        photos.value = [...photos.value, ...response.data.filter(p => !seen.has(p.id))]
      } else {
        photos.value = response.data
      }
      total.value = response.total
      return true
    } catch (error) {
      if (seq === requestSeq) reportFetchError(error)
      return false
    } finally {
      if (seq === requestSeq) {
        loading.value = false
        loadingMore.value = false
      }
    }
  }

  /**
   * Re-read pages 1..`pageCount` and swap them in at once, so the photos
   * already loaded stay loaded (and the grid does not flash) after an edit
   * such as a before/after pairing.
   */
  async function reloadPhotos(
    patientId: string,
    filters: PhotoFilters,
    pageCount: number
  ): Promise<boolean> {
    const seq = ++requestSeq
    loading.value = false
    loadingMore.value = false
    try {
      const rows: Document[] = []
      const seen = new Set<string>()
      let latestTotal = 0
      for (let page = 1; page <= Math.max(pageCount, 1); page++) {
        const response = await requestPage(patientId, { ...filters, page })
        if (seq !== requestSeq) return false
        for (const p of response.data) {
          if (!seen.has(p.id)) {
            seen.add(p.id)
            rows.push(p)
          }
        }
        latestTotal = response.total
        if (response.data.length === 0) break
      }
      photos.value = rows
      total.value = latestTotal
      return true
    } catch (error) {
      if (seq === requestSeq) reportFetchError(error)
      return false
    }
  }

  async function uploadPhoto(
    patientId: string,
    input: PhotoUploadInput
  ): Promise<Document | null> {
    uploading.value = true
    try {
      const formData = new FormData()
      formData.append('file', input.file)
      formData.append('title', input.title)
      formData.append('media_kind', input.media_kind ?? 'photo')
      if (input.media_category) formData.append('media_category', input.media_category)
      if (input.media_subtype) formData.append('media_subtype', input.media_subtype)
      if (input.captured_at) formData.append('captured_at', input.captured_at)
      if (input.paired_document_id) {
        formData.append('paired_document_id', input.paired_document_id)
      }
      if (input.description) formData.append('description', input.description)

      const response = await api.post<ApiResponse<Document>>(
        `/api/v1/media/patients/${patientId}/photos`,
        formData,
        { errorToast: false }
      )
      toast.add({
        title: t('common.success'),
        description: t('photoGallery.uploadSuccess'),
        color: 'success'
      })
      return response.data
    } catch (error) {
      console.error('Error uploading photo:', error)
      toast.add({
        title: t('common.error'),
        description: t('photoGallery.uploadError'),
        color: 'error'
      })
      return null
    } finally {
      uploading.value = false
    }
  }

  async function updatePhotoMetadata(
    documentId: string,
    patch: PhotoMetadataUpdate
  ): Promise<Document | null> {
    try {
      const response = await api.patch<ApiResponse<Document>>(
        `/api/v1/media/documents/${documentId}/photo-metadata`,
        patch,
        { errorToast: false }
      )
      const idx = photos.value.findIndex(p => p.id === documentId)
      if (idx !== -1) photos.value[idx] = response.data
      return response.data
    } catch (error) {
      console.error('Error updating photo metadata:', error)
      toast.add({ title: t('common.error'), color: 'error' })
      return null
    }
  }

  async function pairPhotos(a: string, b: string): Promise<Document | null> {
    try {
      const response = await api.post<ApiResponse<Document>>(
        `/api/v1/media/documents/${a}/pair/${b}`,
        {},
        { errorToast: false }
      )
      toast.add({
        title: t('photoGallery.pair.paired'),
        color: 'success'
      })
      return response.data
    } catch (error) {
      console.error('Error pairing photos:', error)
      toast.add({ title: t('common.error'), color: 'error' })
      return null
    }
  }

  async function unpair(documentId: string): Promise<boolean> {
    try {
      await api.del(`/api/v1/media/documents/${documentId}/pair`, { errorToast: false })
      return true
    } catch (error) {
      console.error('Error unpairing:', error)
      toast.add({ title: t('common.error'), color: 'error' })
      return false
    }
  }

  return {
    photos,
    total,
    loading,
    loadingMore,
    uploading,
    fetchPhotos,
    reloadPhotos,
    uploadPhoto,
    updatePhotoMetadata,
    pairPhotos,
    unpair
  }
}
