import { mountSuspended } from '@nuxt/test-utils/runtime'
import { describe, expect, it } from 'vitest'
import CopilotMarkdown from '../../module_layers/copilot/frontend/components/CopilotMarkdown.vue'

async function html(text: string): Promise<string> {
  const wrapper = await mountSuspended(CopilotMarkdown, { props: { text } })
  try {
    return wrapper.html()
  } finally {
    wrapper.unmount()
  }
}

describe('assistant markdown', () => {
  it('loads nothing from a remote address', async () => {
    const out = await html([
      '![a](https://x.test/1)',
      '<img src="https://x.test/2">',
      '<video poster="https://x.test/3"></video>',
      '<input type="image" src="https://x.test/4">',
      '<p style="background:url(https://x.test/5)">text</p>',
      '<table background="https://x.test/6"><tr><td>cell</td></tr></table>'
    ].join('\n\n'))
    expect(out).not.toContain('x.test')
    expect(out).toContain('text')
  })

  it('keeps the formatting answers use', async () => {
    const out = await html('## Title\n\n**bold** [link](https://x.test)\n\n- [x] done\n\n3. three\n\n| a | b |\n|:-:|---|\n| 1 | 2 |')
    for (const piece of ['<h2', '<strong>bold</strong>', 'href="https://x.test"', 'type="checkbox"', 'start="3"', '<table', 'align="center"']) {
      expect(out).toContain(piece)
    }
  })
})
