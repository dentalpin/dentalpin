// @vitest-environment node
import { readFileSync, readdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, it } from 'vitest'

it('provides the reassignment page messages under reports in every base locale', () => {
  const directory = resolve(__dirname, '../../i18n/locales')
  for (const file of readdirSync(directory)) {
    if (!file.endsWith('.json') || file === 'pt-BR.json') continue
    const messages = JSON.parse(readFileSync(resolve(directory, file), 'utf8'))
    expect(messages.reports.reassignPerformer, file).toMatchObject({
      nav: expect.any(String),
      pageTitle: expect.any(String),
      confirmAction: expect.any(String),
      columns: { patient: expect.any(String) }
    })
  }
})
