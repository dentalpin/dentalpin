export type PdfDocument = 'budget' | 'invoice'

export function useDocumentPdf() {
  const api = useApi()
  const { locale } = useI18n()

  return async (kind: PdfDocument, id: string, draft: boolean, signal: AbortSignal) => {
    const base = kind === 'budget' ? 'budget/budgets' : 'billing/invoices'
    const path = `/api/v1/${base}/${id}/pdf${draft ? '/preview' : ''}`
    const response = await api.raw(`${path}?locale=${encodeURIComponent(locale.value)}`, { signal })
    if (!response.ok) throw new Error('PDF unavailable')
    const blob = await response.blob()
    if (!blob.size || blob.type !== 'application/pdf') throw new Error('Invalid PDF response')
    return blob
  }
}
