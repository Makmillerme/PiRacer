import clsx from 'clsx'

type Props = {
  label: string
  active?: boolean
  danger?: boolean
  className?: string
  onDown: () => void
  onUp: () => void
}

export function PadButton({
  label,
  active,
  danger,
  className,
  onDown,
  onUp,
}: Props) {
  return (
    <button
      type="button"
      className={clsx(
        'flex h-[76px] w-[76px] touch-none items-center justify-center rounded-2xl border-2 text-2xl font-bold shadow-lg backdrop-blur-md transition md:h-22 md:w-22',
        danger
          ? 'min-w-24 h-12 border-red-400/60 bg-red-950/60'
          : 'border-white/30 bg-slate-950/55',
        active && (danger ? 'bg-red-600/90' : 'scale-95 border-sky-300 bg-sky-700/85'),
        className,
      )}
      onPointerDown={(e) => {
        e.preventDefault()
        e.stopPropagation()
        try {
          e.currentTarget.setPointerCapture(e.pointerId)
        } catch {
          /* ignore */
        }
        onDown()
      }}
      onPointerUp={(e) => {
        e.preventDefault()
        onUp()
      }}
      onPointerCancel={(e) => {
        e.preventDefault()
        onUp()
      }}
      onLostPointerCapture={(e) => {
        e.preventDefault()
        onUp()
      }}
      onPointerLeave={(e) => {
        // Touch pads: if capture was lost without up, still release
        if (e.buttons === 0) onUp()
      }}
      onContextMenu={(e) => e.preventDefault()}
    >
      {label}
    </button>
  )
}
