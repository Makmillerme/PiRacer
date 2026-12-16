import { useCallback, useEffect, useRef, useState } from 'react'
import {
  buildDriveCmd,
  powerToPct,
  type DriveMode,
  type SharedSettings,
} from '../lib/drive'

type Pressed = Set<string>

type SoundUi = { duty: number; dither_hz: number }

async function postSettings(patch: Record<string, unknown>) {
  const r = await fetch('/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
    cache: 'no-store',
  })
  return (await r.json()) as SharedSettings & { type?: string; sound?: SoundUi }
}

export function useDrive() {
  const [power, setPowerLocal] = useState(90)
  const [stopCm, setStopCmLocal] = useState(35)
  const [mode, setModeLocal] = useState<DriveMode>('manual')
  const [sound, setSound] = useState<SoundUi>({ duty: 0.17, dither_hz: 250 })
  const [status, setStatus] = useState('connecting…')
  const [live, setLive] = useState('t=0 s=0')
  const pressed = useRef<Pressed>(new Set())
  const wsRef = useRef<WebSocket | null>(null)
  const lastCmd = useRef('')

  const applyShared = useCallback((s: Partial<SharedSettings> & { sound?: SoundUi }) => {
    if (s.power != null) setPowerLocal(powerToPct(Number(s.power)))
    if (s.stop_cm != null) {
      const cm = Math.round(Number(s.stop_cm) / 5) * 5
      setStopCmLocal(Math.max(20, Math.min(60, cm)))
    }
    if (s.mode === 'manual' || s.mode === 'line') {
      setModeLocal(s.mode)
    }
    if (s.sound && typeof s.sound === 'object') {
      setSound({
        duty: Number(s.sound.duty),
        dither_hz: Number(s.sound.dither_hz),
      })
    }
  }, [])

  const send = useCallback((cmd: string, force = false) => {
    if (!force && cmd === lastCmd.current) return
    lastCmd.current = cmd
    const ws = wsRef.current
    if (ws && ws.readyState === 1) {
      ws.send(cmd)
      return
    }
    void fetch(`/cmd?c=${encodeURIComponent(cmd)}`, {
      cache: 'no-store',
      keepalive: true,
    }).catch(() => undefined)
  }, [])

  const sync = useCallback(
    (force = false) => {
      const p = pressed.current
      let t = 0
      let s = 0
      let hardStop = false
      if (p.has('w')) t = 1
      if (p.has('s')) t = -1
      if (p.has('a')) s = 1
      if (p.has('d')) s = -1
      if (p.has('x')) {
        t = 0
        s = 0
        hardStop = true
      }
      setLive(`t=${t} s=${s}${hardStop ? ' STOP' : ''}`)
      send(buildDriveCmd({ t, s, hardStop }), force)
    },
    [send],
  )

  const setPower = useCallback(
    (n: number) => {
      const pct = Math.max(10, Math.min(100, Math.round(n / 10) * 10))
      setPowerLocal(pct)
      void postSettings({ power: pct })
        .then(applyShared)
        .catch(() => undefined)
    },
    [applyShared],
  )

  const setStopCm = useCallback(
    (n: number) => {
      const cm = Math.max(20, Math.min(60, Math.round(n / 5) * 5))
      setStopCmLocal(cm)
      void postSettings({ stop_cm: cm })
        .then(applyShared)
        .catch(() => undefined)
    },
    [applyShared],
  )

  const setMode = useCallback(
    (m: DriveMode) => {
      setModeLocal(m)
      void postSettings({ mode: m })
        .then(applyShared)
        .catch(() => undefined)
    },
    [applyShared],
  )

  const saveSound = useCallback(
    async (patch: { duty?: number; dither_hz?: number }) => {
      try {
        const j = await postSettings({ sound: patch })
        applyShared(j)
      } catch {
        /* ignore */
      }
    },
    [applyShared],
  )

  const down = useCallback(
    (key: string) => {
      if (!key || pressed.current.has(key)) return
      pressed.current.add(key)
      sync(true)
    },
    [sync],
  )

  const up = useCallback(
    (key: string) => {
      if (!key) return
      pressed.current.delete(key)
      if (key === 'x') pressed.current.clear()
      sync(true)
    },
    [sync],
  )

  const stopAll = useCallback(() => {
    pressed.current.clear()
    lastCmd.current = ''
    send(buildDriveCmd({ t: 0, s: 0, hardStop: true }), true)
    setLive('t=0 s=0 STOP')
  }, [send])

  useEffect(() => {
    const connect = () => {
      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
      const ws = new WebSocket(`${proto}//${location.host}/ws`)
      wsRef.current = ws
      ws.onopen = () => {
        setStatus('ws ok')
        send(lastCmd.current || buildDriveCmd({ t: 0, s: 0 }))
      }
      ws.onclose = () => {
        setStatus('ws reconnect…')
        setTimeout(connect, 400)
      }
      ws.onerror = () => {
        try {
          ws.close()
        } catch {
          /* ignore */
        }
      }
      ws.onmessage = (ev) => {
        if (typeof ev.data !== 'string' || !ev.data) return
        if (ev.data.startsWith('{')) {
          try {
            const j = JSON.parse(ev.data) as SharedSettings & {
              type?: string
              sound?: SoundUi
            }
            if (j.type === 'settings' || j.power != null || j.mode != null) {
              applyShared(j)
            }
          } catch {
            /* ignore */
          }
          return
        }
        setStatus(ev.data)
      }
    }
    connect()
    void fetch('/settings', { cache: 'no-store' })
      .then((r) => r.json())
      .then((j) => applyShared(j as SharedSettings))
      .catch(() => undefined)
    return () => {
      try {
        wsRef.current?.close()
      } catch {
        /* ignore */
      }
    }
  }, [applyShared, send])

  useEffect(() => {
    const id = window.setInterval(() => {
      if (pressed.current.size) sync(true)
    }, 80)
    return () => clearInterval(id)
  }, [sync])

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const map: Record<string, string> = {
        KeyW: 'w',
        KeyA: 'a',
        KeyS: 's',
        KeyD: 'd',
        Space: 'x',
      }
      if (e.code === 'KeyQ') {
        e.preventDefault()
        send('q=1', true)
        return
      }
      if (e.code === 'KeyE') {
        e.preventDefault()
        send('e=1', true)
        return
      }
      const k = map[e.code]
      if (!k) return
      e.preventDefault()
      down(k)
    }
    const onKeyUp = (e: KeyboardEvent) => {
      const map: Record<string, string> = {
        KeyW: 'w',
        KeyA: 'a',
        KeyS: 's',
        KeyD: 'd',
        Space: 'x',
      }
      const k = map[e.code]
      if (!k) return
      e.preventDefault()
      up(k)
    }
    const onBlur = () => stopAll()
    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('keyup', onKeyUp)
    window.addEventListener('blur', onBlur)
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) stopAll()
    })
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('keyup', onKeyUp)
      window.removeEventListener('blur', onBlur)
    }
  }, [down, send, stopAll, up])

  const toggleSteerLock = useCallback(
    (side: 'left' | 'right') => {
      send(side === 'left' ? 'q=1' : 'e=1', true)
    },
    [send],
  )

  return {
    power,
    setPower,
    stopCm,
    setStopCm,
    mode,
    setMode,
    sound,
    saveSound,
    applyShared,
    status,
    setStatus,
    live,
    down,
    up,
    stopAll,
    pressed,
    toggleSteerLock,
  }
}
