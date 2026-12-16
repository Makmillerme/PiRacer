import { useCallback, useEffect, useRef, useState } from 'react'
import {
  buildDriveCmd,
  defaultColorSettings,
  defaultLineSettings,
  powerToPct,
  type CamSettings,
  type ColorSettings,
  type DriveMode,
  type LineSettings,
  type SharedSettings,
} from '../lib/drive'

type Pressed = Set<string>

type SoundUi = { duty: number; dither_hz: number }

const defaultCam = (): CamSettings => ({
  w: 480,
  h: 360,
  fps: 30,
  quality: 52,
  zoom: 1,
})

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
  const [aiRunning, setAiRunningLocal] = useState(false)
  const [sound, setSound] = useState<SoundUi>({ duty: 0.17, dither_hz: 250 })
  const [cam, setCam] = useState<CamSettings>(defaultCam)
  const [color, setColor] = useState<ColorSettings>(defaultColorSettings)
  const [line, setLine] = useState<LineSettings>(defaultLineSettings)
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
    if (s.mode === 'manual' || s.mode === 'color' || s.mode === 'line') {
      setModeLocal(s.mode)
    }
    if (s.ai_running != null) setAiRunningLocal(Boolean(s.ai_running))
    if (s.cam && typeof s.cam === 'object') {
      setCam({
        w: Number(s.cam.w) || 480,
        h: Number(s.cam.h) || 360,
        fps: Number(s.cam.fps) || 30,
        quality: Number(s.cam.quality) || 52,
        zoom: Number(s.cam.zoom) || 1,
        sizes: s.cam.sizes,
        fps_choices: s.cam.fps_choices,
      })
    }
    if (s.color && typeof s.color === 'object') {
      setColor({ ...defaultColorSettings(), ...s.color })
    }
    if (s.line && typeof s.line === 'object') {
      setLine({ ...defaultLineSettings(), ...s.line })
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

  const setPower = useCallback((n: number) => {
    const pct = Math.max(10, Math.min(100, Math.round(n / 10) * 10))
    setPowerLocal(pct)
  }, [])

  const commitPower = useCallback(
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
      setAiRunningLocal(false)
      void postSettings({ mode: m, ai_running: false })
        .then(applyShared)
        .catch(() => undefined)
    },
    [applyShared],
  )

  const setAiRunning = useCallback(
    (running: boolean) => {
      setAiRunningLocal(running)
      void postSettings({ ai_running: running })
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

  const saveCam = useCallback(
    async (patch: Partial<CamSettings>) => {
      try {
        const j = await postSettings({ cam: patch })
        applyShared(j)
        setStatus(
          `cam ${j.cam?.w || '?'}×${j.cam?.h || '?'} @${j.cam?.fps || '?'} z${j.cam?.zoom || '?'} q${j.cam?.quality || '?'}`,
        )
      } catch {
        setStatus('cam FAIL')
      }
    },
    [applyShared],
  )

  const saveColor = useCallback(
    async (patch: Partial<ColorSettings>) => {
      try {
        const j = await postSettings({ color: patch })
        applyShared(j)
        setStatus(`color ${j.color?.preset || 'custom'}`)
      } catch {
        setStatus('color FAIL')
      }
    },
    [applyShared],
  )

  const saveLine = useCallback(
    async (patch: Partial<LineSettings>) => {
      try {
        const j = await postSettings({ line: patch })
        applyShared(j)
        setStatus(
          `line scan ${Math.round((j.line?.scan_y || 0) * 100)}% h=${Math.round((j.line?.scan_h || 0) * 100)}%`,
        )
      } catch {
        setStatus('line FAIL')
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
    commitPower,
    stopCm,
    setStopCm,
    mode,
    setMode,
    aiRunning,
    setAiRunning,
    sound,
    saveSound,
    cam,
    saveCam,
    color,
    saveColor,
    line,
    saveLine,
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
