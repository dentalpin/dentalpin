/**
 * A query value used as a link target, only when it is a path of this app.
 * `//host`, `/\host` and `/<tab>/host` lead to another site in a browser.
 */
export function inAppPath(value: unknown): string | undefined {
  return typeof value === 'string' && /^\/(?![/\\\s])/.test(value) ? value : undefined
}
