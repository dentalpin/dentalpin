/**
 * Display labels for the media taxonomy (`photo_taxonomy.py`).
 *
 * Documents carry the stored codes (`photo`, `intraoral`, `lateral_left`);
 * the read side (gallery card, lightbox, pair picker) shows the same
 * `photoGallery.kind/cat/sub.*` labels as the upload dialog. A code with no
 * key is shown as stored rather than as a raw i18n key path.
 */

type Translate = (key: string) => string

// Subtype codes whose i18n key is shorter than the stored value.
const SUBTYPE_KEY: Record<string, string> = {
  cephalometric_lateral: 'ceph_lat',
  cephalometric_pa: 'ceph_pa'
}

// `t` (unlike `te`) walks the fallback chain, so pt-BR gets pt's labels;
// a missing key comes back as the key itself.
function label(t: Translate, key: string, code: string): string {
  const text = t(key)
  return text && text !== key ? text : code
}

export function mediaKindLabel(t: Translate, kind: string): string {
  return label(t, `photoGallery.kind.${kind}`, kind)
}

export function mediaCategoryLabel(t: Translate, category: string): string {
  return label(t, `photoGallery.cat.${category}`, category)
}

export function mediaSubtypeLabel(t: Translate, subtype: string): string {
  return label(t, `photoGallery.sub.${SUBTYPE_KEY[subtype] ?? subtype}`, subtype)
}
