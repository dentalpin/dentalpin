import DOMPurify from 'isomorphic-dompurify'

// Never insert email HTML into the app. Keep only the embedded PNG in the
// shared header, then use a sandboxed srcdoc with no navigation or network.
export function emailPreview(source: string): string {
  const logo = source.match(/<img class="logo"[^>]* src="(data:image\/png;base64,[A-Za-z0-9+/]+=*)"/)?.[1]
  const sanitized = DOMPurify.sanitize(source, {
    WHOLE_DOCUMENT: true,
    ADD_TAGS: ['style'],
    FORBID_TAGS: ['meta', 'base', 'link', 'iframe', 'object', 'embed', 'form'],
    FORBID_ATTR: ['href', 'src', 'srcset', 'poster', 'action', 'formaction']
  })
  const policy = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; form-action \'none\'; base-uri \'none\'">'
  const isolated = sanitized.replace(/<head[^>]*>/i, head => head + policy)
  return logo ? isolated.replace('<img class="logo"', `<img class="logo" src="${logo}"`) : isolated
}
