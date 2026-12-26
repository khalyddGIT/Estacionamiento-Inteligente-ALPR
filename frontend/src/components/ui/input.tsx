import type { ComponentProps } from 'react'

import { cn } from '../../lib/utils'

export function Input({ className, type = 'text', ...props }: ComponentProps<'input'>) {
  return (
    <input
      type={type}
      className={cn(
        'flex h-9 w-full rounded-lg border border-line bg-panel2 px-3 py-1 text-sm text-fg shadow-sm transition-colors outline-none placeholder:text-subtle focus-visible:border-info/50 focus-visible:ring-2 focus-visible:ring-info/25 disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
      {...props}
    />
  )
}
