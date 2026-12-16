import clsx from 'clsx'
import { useEffect, useState } from 'react'
import {
  driveModeLabel,
  dutyToVol,
  nextDriveMode,
  volToDuty,
  type DriveMode,
} from '../lib/drive'

type SoundCfg = {
  duty: number
  dither_hz: number
}

type Props = {
  open: boolean
  onClose: () => void
  power: number
  setPower: (n: number) => void
  mode: DriveMode
  setMode: (m: DriveMode) => void
  sound: SoundCfg
  saveSound: (patch: { duty?: number; dither_hz?: number }) => Promise<void>
  onStatus: (s: string) => void
}

export function SettingsSheet({
  open,
  onClose,
  power,
  setPower,
  mode,
  setMode,
  sound,
  saveSound,
  onStatus,
}: Props) {
  const [vol, setVol] = useState(70)
  const [hz, setHz] = useState(250)

  useEffect(() => {
    if (sound?.duty != null) setVol(dutyToVol(Number(sound.duty)))
    if (sound?.dither_hz != null) {
      setHz(Math.round(Number(sound.dither_hz) / 10) * 10)
    }
  }, [sound])

  async function persistSound(nextVol = vol, nextHz = hz) {
    await saveSound({ duty: volToDuty(nextVol), dither_hz: nextHz })
  }

  async function testSound() {
    await persistSound()
    onStatus('sound…')
    try {
      const r = await fetch('/sound/test', { method: 'POST', cache: 'no-store' })
      const j = await r.json()
      onStatus(
        j.ok
          ? `sound OK ${Math.round((j.duty || 0) * 100)}% ${Math.round(j.dither_hz || 0)}Hz`
          : `sound FAIL ${j.error || ''}`,
      )
    } catch {
      onStatus('sound FAIL')
    }
  }

  return (
    <>
      <div
        className={clsx(
          'fixed inset-0 z-40 bg-black/50 transition',
          open ? 'opacity-100' : 'pointer-events-none opacity-0',
        )}
        onClick={onClose}
      />
      <aside
        className={clsx(
          'fixed left-0 top-0 z-50 flex h-dvh max-h-dvh w-[min(92vw,360px)] flex-col border-r border-white/15 bg-[#0b1220]/95 pt-[calc(12px+env(safe-area-inset-top))] shadow-2xl backdrop-blur-xl transition-transform duration-200',
          open ? 'translate-x-0' : '-translate-x-full',
        )}
      >
        <div className="flex shrink-0 items-center justify-between gap-3 px-4 pb-3">
          <h2 className="text-lg font-semibold">Налаштування</h2>
          <button
            type="button"
            className="rounded-xl border border-white/20 px-3 py-1.5 text-sm"
            onClick={onClose}
          >
            Закрити
          </button>
        </div>

        <div className="min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-y-contain px-4 pb-[calc(16px+env(safe-area-inset-bottom))]">
          <div className="flex flex-col gap-4">
            <label className="flex flex-col gap-2 rounded-2xl border border-white/15 bg-white/5 p-3">
              <div className="flex justify-between text-sm font-semibold">
                <span>Потужність</span>
                <span>{power}%</span>
              </div>
              <input
                type="range"
                min={10}
                max={100}
                step={10}
                value={power}
                onChange={(e) => setPower(Number(e.target.value))}
              />
            </label>

            <div className="rounded-2xl border border-white/15 bg-white/5 p-3">
              <div className="mb-2 text-sm font-semibold">Режим</div>
              <p className="mb-2 text-xs text-white/60">
                MAN — лише пульт WASD · LINE — їзда по чорній смузі на білому
                треку (OpenCV). STOP повертає в MAN.
              </p>
              <button
                type="button"
                className={clsx(
                  'h-11 w-full rounded-xl border-2 font-bold',
                  mode === 'line'
                    ? 'border-amber-300 bg-amber-700/85'
                    : 'border-white/25 bg-slate-900/60',
                )}
                onClick={() => setMode(nextDriveMode(mode))}
              >
                {driveModeLabel(mode)}
                {mode === 'line' ? ' · смуга' : ' · пульт'}
              </button>
            </div>

            <div className="rounded-2xl border border-white/15 bg-white/5 p-3">
              <div className="mb-3 text-sm font-semibold">
                Звук Wi‑Fi (мотори-динамік)
              </div>
              <label className="mb-3 flex flex-col gap-2">
                <div className="flex justify-between text-sm">
                  <span>VOL</span>
                  <span>{vol}</span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={100}
                  value={vol}
                  onChange={(e) => setVol(Number(e.target.value))}
                  onPointerUp={() => void persistSound()}
                  onTouchEnd={() => void persistSound()}
                />
              </label>
              <label className="mb-3 flex flex-col gap-2">
                <div className="flex justify-between text-sm">
                  <span>HZ</span>
                  <span>{hz}</span>
                </div>
                <input
                  type="range"
                  min={80}
                  max={320}
                  step={10}
                  value={hz}
                  onChange={(e) =>
                    setHz(Math.round(Number(e.target.value) / 10) * 10)
                  }
                  onPointerUp={() => void persistSound()}
                  onTouchEnd={() => void persistSound()}
                />
              </label>
              <button
                type="button"
                className="h-11 w-full rounded-xl border-2 border-sky-300/70 bg-sky-700/80 font-bold"
                onClick={() => void testSound()}
              >
                ТЕСТ ЗВУКУ
              </button>
              <p className="mt-2 text-xs text-white/55">
                Duty ≤ 20% — колеса не крутяться, лише вібрація.
              </p>
            </div>
          </div>
        </div>
      </aside>
    </>
  )
}
