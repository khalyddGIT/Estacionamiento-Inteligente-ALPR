import { cva, type VariantProps } from 'class-variance-authority'
import type { ComponentProps } from 'react'

import { cn } from '../../lib/utils'

const badgeVariants = cva(
  'inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-2 py-0.5 font-mono text-[11px] font-medium leading-none',
  {
    variants: {
      variant: {
        default: 'border-line bg-panel2 text-muted',
        valid: 'border-ok/30 bg-ok/10 text-emerald-300',
        invalid: 'border-brand/35 bg-brand/10 text-red-300',
        special: 'border-warn/35 bg-warn/10 text-amber-300',
        info: 'border-info/30 bg-info/10 text-sky-300',
        outline: 'border-line bg-transparent text-fg',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
)

export type BadgeProps = ComponentProps<'span'> & VariantProps<typeof badgeVariants>

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />
}
