import { useEffect, useState } from 'react'
import { PadButton } from './components/PadButton'
import { SettingsSheet } from './components/SettingsSheet'
import { useDrive } from './hooks/useDrive'
import { useFullscreen } from './hooks/useFullscreen'
import {
  driveModeLabel,
  type ColorSettings,
  type DriveMode,
  type LineSettings,
} from './lib/drive'

function asDriveMode(m: string | undefined): DriveMode | undefined {
  if (m === 'manual' || m === 'color' || m === 'line') return m
  return undefined
}

type NetInfo = {
  batt_pct: number | null
  ip: string
  ssid: string
  mode?: string
  power?: number
  cam?: {
    w: number
    h: number
    fps: number
    quality: number
    zoom: number
    sizes?: { w: number; h: number; label: string }[]
    fps_choices?: number[]
  }
  line_ok?: boolean
  color_ok?: boolean
  color_phase?: string
  color_area?: number
  ai_running?: boolean
  color?: ColorSettings
  line?: LineSettings
  vision_hz?: number
  steer_lock?: 'left' | 'right' | null
}

export default function App() {
  const drive = useDrive()
  const fs = useFullscreen()
  const [sheetOpen, setSheetOpen] = useState(false)
  const [net, setNet] = useState<NetInfo>({
    batt_pct: null,
    ip: '…',
    ssid: '…',
  })
  const [pressedUi, setPressedUi] = useState<Record<string, boolean>>({})
  const [streamNonce] = useState(() => Date.now())

  const setStatus = drive.setStatus
  const applyShared = drive.applyShared

  useEffect(() => {
    const tick = async () => {
      try {
        const r = await fetch('/status', { cache: 'no-store' })
        const j = (await r.json()) as NetInfo
        setNet(j)
        applyShared({
          // while settings open, skip power/cam to avoid fighting sliders
          power: sheetOpen ? undefined : j.power,
          mode: asDriveMode(j.mode),
          ai_running: j.ai_running,
          cam: sheetOpen ? undefined : j.cam,
          color: sheetOpen ? undefined : j.color,
          line: sheetOpen ? undefined : j.line,
        })
        if (!sheetOpen) {
          const bits: string[] = []
          bits.push(driveModeLabel(asDriveMode(j.mode) || 'manual'))
          bits.push(`${Math.round((j.power || 0) * 100)}%`)
          if (j.cam?.w && j.cam?.h) {
            bits.push(`${j.cam.w}×${j.cam.h}@${j.cam.fps || '?'}`)
          }
          if (j.mode === 'line' || j.mode === 'color') {
            bits.push(j.ai_running ? 'RUN' : 'armed')
          }
          if (j.mode === 'line') {
            bits.push(j.line_ok ? 'смуга OK' : 'смуга LOST')
            if (j.vision_hz != null) bits.push(`${Math.round(j.vision_hz)}Hz`)
          }
          if (j.mode === 'color') {
            bits.push(
              j.color_ok
                ? `слід a=${(j.color_area ?? 0).toFixed(3)}`
                : j.color_phase || 'idle',
            )
            if (j.vision_hz != null) bits.push(`${Math.round(j.vision_hz)}Hz`)
          }
          setStatus(bits.join(' · '))
        }
      } catch {
        /* ignore */
      }
    }
    void tick()
    const id = window.setInterval(tick, 500)
    return () => clearInterval(id)
  }, [applyShared, setStatus, sheetOpen])

  function padDown(key: string) {
    setPressedUi((p) => ({ ...p, [key]: true }))
    drive.down(key)
  }
  function padUp(key: string) {
    setPressedUi((p) => ({ ...p, [key]: false }))
    drive.up(key)
  }

  return (
    <div className="relative h-full w-full overflow-hidden bg-black">
      <img
        src={`/stream.mjpg?n=${streamNonce}`}
        alt="camera"
        className="absolute inset-0 h-full w-full object-cover"
        draggable={false}
      />

      <div className="pointer-events-none absolute inset-x-0 top-0 z-10 flex items-start justify-between gap-3 p-3 pt-[calc(10px+env(safe-area-inset-top))]">
        <div className="pointer-events-auto flex gap-2">
          <button
            type="button"
            aria-label="Налаштування"
            className="flex h-11 w-11 items-center justify-center rounded-2xl border border-white/25 bg-slate-950/65 text-xl font-bold shadow-lg backdrop-blur-md"
            onClick={() => setSheetOpen(true)}
          >
            ☰
          </button>
          <button
            type="button"
            aria-label={fs.active ? 'Вийти з повного екрана' : 'Повний екран'}
            className="flex h-11 min-w-11 items-center justify-center rounded-2xl border border-white/25 bg-slate-950/65 px-3 text-sm font-bold shadow-lg backdrop-blur-md"
            onClick={() => {
              void fs.toggle().then((r) => {
                if (!r.ok) {
                  setStatus(
                    'Повний екран заблоковано браузером — поверни телефон горизонтально і свайпни стрічку вгору',
                  )
                }
              })
            }}
          >
            {fs.active ? '✕' : '⛶'}
          </button>
        </div>
        <div className="pointer-events-auto">
          <PadButton
            label="STOP"
            danger
            active={!!pressedUi.x}
            className="px-4"
            onDown={() => padDown('x')}
            onUp={() => padUp('x')}
          />
        </div>
      </div>

      <div className="pointer-events-none absolute left-3 top-[calc(64px+env(safe-area-inset-top))] z-10 max-w-[min(70vw,280px)] text-xs leading-snug text-white drop-shadow">
        <div className="font-semibold">PiRacer</div>
        <div className="font-bold">{drive.live}</div>
        <div className="opacity-90">{drive.status}</div>
        <div className="mt-0.5 opacity-80">
          BAT {net.batt_pct != null ? `${net.batt_pct}%` : '--%'}
          {' · '}
          {net.ip || '…'}
          {' · '}
          WiFi {net.ssid || '…'}
        </div>
      </div>

      <div className="absolute bottom-[calc(18px+env(safe-area-inset-bottom))] left-[calc(14px+env(safe-area-inset-left))] z-20 flex touch-none flex-col gap-2">
        <div className="flex gap-3">
          <PadButton
            label="Q"
            active={net.steer_lock === 'left'}
            className="h-14 w-14 text-lg md:h-16 md:w-16"
            onDown={() => drive.toggleSteerLock('left')}
            onUp={() => undefined}
          />
          <PadButton
            label="E"
            active={net.steer_lock === 'right'}
            className="h-14 w-14 text-lg md:h-16 md:w-16"
            onDown={() => drive.toggleSteerLock('right')}
            onUp={() => undefined}
          />
        </div>
        <div className="flex gap-3">
          <PadButton
            label="A"
            active={!!pressedUi.a}
            onDown={() => padDown('a')}
            onUp={() => padUp('a')}
          />
          <PadButton
            label="D"
            active={!!pressedUi.d}
            onDown={() => padDown('d')}
            onUp={() => padUp('d')}
          />
        </div>
      </div>

      <div className="absolute right-[calc(14px+env(safe-area-inset-right))] bottom-[calc(18px+env(safe-area-inset-bottom))] z-20 flex touch-none flex-col gap-3">
        <PadButton
          label="W"
          active={!!pressedUi.w}
          onDown={() => padDown('w')}
          onUp={() => padUp('w')}
        />
        <PadButton
          label="S"
          active={!!pressedUi.s}
          onDown={() => padDown('s')}
          onUp={() => padUp('s')}
        />
      </div>

      <SettingsSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        power={drive.power}
        setPower={drive.setPower}
        commitPower={drive.commitPower}
        mode={drive.mode}
        setMode={drive.setMode}
        aiRunning={drive.aiRunning}
        setAiRunning={drive.setAiRunning}
        sound={drive.sound}
        saveSound={drive.saveSound}
        cam={drive.cam}
        saveCam={drive.saveCam}
        color={drive.color}
        saveColor={drive.saveColor}
        line={drive.line}
        saveLine={drive.saveLine}
        onStatus={drive.setStatus}
      />
    </div>
  )
}
