import { useCallback, useEffect, useState } from 'react'

function fsElement(): Element | null {
  const doc = document as Document & {
    webkitFullscreenElement?: Element | null
  }
  return document.fullscreenElement ?? doc.webkitFullscreenElement ?? null
}

async function requestFs(el: Element): Promise<void> {
  const anyEl = el as Element & {
    webkitRequestFullscreen?: () => Promise<void> | void
  }
  if (el.requestFullscreen) {
    await el.requestFullscreen()
    return
  }
  if (anyEl.webkitRequestFullscreen) {
    await anyEl.webkitRequestFullscreen()
    return
  }
  throw new Error('fullscreen unsupported')
}

async function exitFs(): Promise<void> {
  const doc = document as Document & {
    webkitExitFullscreen?: () => Promise<void> | void
  }
  if (document.exitFullscreen) {
    await document.exitFullscreen()
    return
  }
  if (doc.webkitExitFullscreen) {
    await doc.webkitExitFullscreen()
  }
}

export function useFullscreen() {
  const [active, setActive] = useState(false)

  useEffect(() => {
    const sync = () => setActive(!!fsElement())
    document.addEventListener('fullscreenchange', sync)
    document.addEventListener('webkitfullscreenchange', sync as EventListener)
    sync()
    return () => {
      document.removeEventListener('fullscreenchange', sync)
      document.removeEventListener(
        'webkitfullscreenchange',
        sync as EventListener,
      )
    }
  }, [])

  const toggle = useCallback(async () => {
    try {
      if (fsElement()) {
        await exitFs()
        return { ok: true as const }
      }
      await requestFs(document.documentElement)
      return { ok: true as const }
    } catch (e) {
      // HTTP LAN is not a secure context — Chrome blocks Fullscreen API.
      // Best-effort: nudge the toolbar away in landscape.
      try {
        window.scrollTo(0, 1)
      } catch {
        /* ignore */
      }
      const msg = e instanceof Error ? e.message : String(e)
      return { ok: false as const, error: msg }
    }
  }, [])

  return { active, toggle }
}
