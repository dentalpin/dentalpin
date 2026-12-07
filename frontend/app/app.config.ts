export default defineAppConfig({
  ui: {
    colors: {
      primary: 'sky',
      neutral: 'stone',
      success: 'green',
      info: 'sky',
      warning: 'amber',
      error: 'red'
    },
    button: {
      defaultVariants: {
        size: 'sm',
        color: 'neutral',
        variant: 'soft'
      },
      slots: {
        base: 'disabled:!cursor-not-allowed disabled:!bg-[#E5E7EB] disabled:!text-[#4B5563] disabled:!opacity-100 aria-disabled:!cursor-not-allowed aria-disabled:!bg-[#E5E7EB] aria-disabled:!text-[#4B5563] aria-disabled:!opacity-100 dark:disabled:!bg-[#52525B] dark:disabled:!text-[#E4E4E7] dark:aria-disabled:!bg-[#52525B] dark:aria-disabled:!text-[#E4E4E7]'
      },
      compoundVariants: [
        {
          color: 'primary',
          variant: 'soft',
          class: '!bg-[#00A7EF] !text-white hover:!bg-[#0089C6] active:!bg-[#0089C6]'
        },
        {
          color: 'primary',
          variant: 'subtle',
          class: '!bg-[#00A7EF] !text-white !ring-transparent hover:!bg-[#0089C6] active:!bg-[#0089C6]'
        },
        {
          color: 'primary',
          variant: 'solid',
          class: '!bg-[#00A7EF] !text-white hover:!bg-[#0089C6] active:!bg-[#0089C6]'
        }
      ]
    },
    badge: {
      defaultVariants: {
        variant: 'subtle',
        size: 'sm'
      }
    },
    card: {
      slots: {
        root: 'bg-[var(--color-surface)] ring-1 ring-[var(--color-border)] shadow-[var(--shadow-sm)] rounded-[var(--radius-lg)]',
        header: 'px-4 py-3 sm:px-5 sm:py-4 border-b border-[var(--color-border-subtle)]',
        body: 'p-4 sm:p-5',
        footer: 'px-4 py-3 sm:px-5 sm:py-4 border-t border-[var(--color-border-subtle)]'
      }
    },
    modal: {
      slots: {
        overlay: 'bg-[rgba(15,17,22,0.40)] dark:bg-[rgba(0,0,0,0.55)]',
        content: 'bg-[var(--color-surface)] ring-1 ring-[var(--color-border)] shadow-[var(--shadow-lg)] rounded-[var(--radius-xl)]'
      }
    },
    tabs: {
      slots: {
        list: 'bg-[var(--color-surface-muted)] !rounded-[var(--radius-md)] !p-0.5',
        indicator: '!bg-[var(--color-surface)] !shadow-[var(--shadow-xs)] !rounded-[calc(var(--radius-md)-2px)]',
        trigger: 'data-[state=active]:!text-default'
      },
      compoundVariants: [
        {
          color: 'primary',
          variant: 'pill',
          class: {
            indicator: 'bg-[var(--color-surface)]',
            trigger: 'data-[state=active]:text-default focus-visible:outline-[var(--color-primary)]'
          }
        },
        {
          color: 'neutral',
          variant: 'pill',
          class: {
            indicator: 'bg-[var(--color-surface)]',
            trigger: 'data-[state=active]:text-default focus-visible:outline-[var(--color-primary)]'
          }
        }
      ]
    }
  }
})
