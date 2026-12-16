import clsx from 'clsx'
import { useEffect, useRef, useState } from 'react'
import {
  CAM_FPS_FALLBACK,
  CAM_SIZE_FALLBACK,
  COLOR_PRESET_OPTIONS,
  driveModeLabel,
  dutyToVol,
  nextDriveMode,
  volToDuty,
  type CamSettings,
  type ColorSettings,
  type DriveMode,
  type LineSettings,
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
  commitPower: (n: number) => void
  mode: DriveMode
  setMode: (m: DriveMode) => void
  aiRunning: boolean
  setAiRunning: (v: boolean) => void
  sound: SoundCfg
  saveSound: (patch: { duty?: number; dither_hz?: number }) => Promise<void>
  cam: CamSettings
  saveCam: (patch: Partial<CamSettings>) => Promise<void>
  color: ColorSettings
  saveColor: (patch: Partial<ColorSettings>) => Promise<void>
  line: LineSettings
  saveLine: (patch: Partial<LineSettings>) => Promise<void>
  onStatus: (s: string) => void
}

export function SettingsSheet({
  open,
  onClose,
  power,
  setPower,
  commitPower,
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
  onStatus,
}: Props) {
  const drag = useRef<string | null>(null)
  const [vol, setVol] = useState(70)
  const [hz, setHz] = useState(250)
  const [quality, setQuality] = useState(52)
  const [zoom, setZoom] = useState(1)
  const [targetArea, setTargetArea] = useState(0.045)
  const [minArea, setMinArea] = useState(0.0001)
  const [searchFwd, setSearchFwd] = useState(1.15)
  const [scanY, setScanY] = useState(0.62)
  const [turnS90, setTurnS90] = useState(1.15)

  useEffect(() => {
    if (drag.current?.startsWith('sound')) return
    if (sound?.duty != null) setVol(dutyToVol(Number(sound.duty)))
    if (sound?.dither_hz != null) {
      setHz(Math.round(Number(sound.dither_hz) / 10) * 10)
    }
  }, [sound])

  useEffect(() => {
    if (drag.current?.startsWith('cam')) return
    if (cam?.quality != null) setQuality(Number(cam.quality))
    if (cam?.zoom != null) setZoom(Number(cam.zoom))
  }, [cam])

  useEffect(() => {
    if (drag.current?.startsWith('color')) return
    if (color?.target_area != null) setTargetArea(Number(color.target_area))
    if (color?.min_area != null) setMinArea(Number(color.min_area))
    if (color?.search_fwd_s != null) setSearchFwd(Number(color.search_fwd_s))
  }, [color])

  useEffect(() => {
    if (drag.current?.startsWith('line')) return
    if (line?.scan_y != null) setScanY(Number(line.scan_y))
  }, [line])

  useEffect(() => {
    if (!open) return
    void fetch('/settings', { cache: 'no-store' })
      .then((r) => r.json())
      .then((j: { turn_s_per_90?: number }) => {
        if (drag.current === 'turn') return
        if (j.turn_s_per_90 != null) setTurnS90(Number(j.turn_s_per_90))
      })
      .catch(() => undefined)
  }, [open])

  const sizes = cam.sizes?.length ? cam.sizes : CAM_SIZE_FALLBACK
  const fpsChoices = cam.fps_choices?.length ? cam.fps_choices : CAM_FPS_FALLBACK
  const sizeKey = `${cam.w}x${cam.h}`
  const modeHint =
    mode === 'color'
      ? ' · маркер'
      : mode === 'line'
        ? ' · смуга'
        : ' · пульт'
  const modeBtnClass =
    mode === 'color'
      ? 'border-rose-300 bg-rose-800/85'
      : mode === 'line'
        ? 'border-amber-300 bg-amber-700/85'
        : 'border-white/25 bg-slate-900/60'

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

  async function persistTurn(v = turnS90) {
    try {
      await fetch('/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ turn_s_per_90: v }),
        cache: 'no-store',
      })
    } catch {
      /* ignore */
    }
  }

  async function runTurnTest(
    deg: number,
    side: 'left' | 'right',
    pattern: 'arc' | 'star' = 'arc',
  ) {
    onStatus(
      pattern === 'star'
        ? 'зірочка 90°…'
        : `star×${deg / 90} ${side} ${deg}°…`,
    )
    try {
      await persistTurn()
      const r = await fetch('/turn/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ deg, side, pattern }),
        cache: 'no-store',
      })
      const j = await r.json()
      onStatus(
        j.ok
          ? `star×${j.stars || 1} ${j.side} ${j.deg}° ${j.duration_s}s @${Math.round((j.power || 0) * 100)}%`
          : `turn FAIL ${j.error || ''}`,
      )
    } catch {
      onStatus('turn FAIL')
    }
  }

  function beginDrag(key: string) {
    drag.current = key
  }
  function endDrag() {
    drag.current = null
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
              <p className="text-xs text-white/55">
                Цей повзунок керує MAN і також COLOR / LINE / розворотами.
              </p>
              <input
                type="range"
                min={10}
                max={100}
                step={10}
                value={power}
                onPointerDown={() => beginDrag('power')}
                onTouchStart={() => beginDrag('power')}
                onChange={(e) => setPower(Number(e.target.value))}
                onPointerUp={(e) => {
                  commitPower(Number(e.currentTarget.value))
                  endDrag()
                }}
                onTouchEnd={(e) => {
                  commitPower(Number(e.currentTarget.value))
                  endDrag()
                }}
              />
            </label>

            <div className="rounded-2xl border border-white/15 bg-white/5 p-3">
              <div className="mb-2 text-sm font-semibold">Режим</div>
              <p className="mb-2 text-xs text-white/60">
                MAN → COLOR → LINE. Після вибору AI — налаштуй і натисни
                СТАРТ. STOP зупиняє й повертає в MAN.
              </p>
              <button
                type="button"
                className={clsx(
                  'h-11 w-full rounded-xl border-2 font-bold',
                  modeBtnClass,
                )}
                onClick={() => setMode(nextDriveMode(mode))}
              >
                {driveModeLabel(mode)}
                {modeHint}
              </button>
            </div>

            {mode === 'color' && (
              <div className="rounded-2xl border border-rose-400/30 bg-rose-950/30 p-3">
                <div className="mb-3 text-sm font-semibold">COLOR — маркер</div>
                <p className="mb-3 text-xs text-white/60">
                  Повний кадр. Overlay показує ціль уже зараз; мотори — лише
                  після СТАРТ.
                </p>
                <div className="mb-3 grid grid-cols-3 gap-2">
                  {COLOR_PRESET_OPTIONS.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      className={clsx(
                        'h-10 rounded-xl border text-xs font-semibold',
                        color.preset === p.id
                          ? 'border-white bg-white/20'
                          : 'border-white/20 bg-black/30',
                      )}
                      onClick={() => void saveColor({ preset: p.id })}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
                <p className="mb-2 text-xs text-white/60">
                  <b>Цільовий розмір</b> — наскільки великим має бути об’єкт у
                  кадрі на «правильній» дистанції (частка екрана). Це не зона
                  пошуку: менше за ціль → під’їзд; близько до цілі → стоп;
                  більше → трохи назад.
                </p>
                <div className="mb-3 grid grid-cols-3 gap-2">
                  {(
                    [
                      { id: 'sm', label: 'Дрібний', target: 0.025, min: 0.00008 },
                      { id: 'md', label: 'Середній', target: 0.045, min: 0.0001 },
                      { id: 'lg', label: 'Великий', target: 0.09, min: 0.0002 },
                    ] as const
                  ).map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      className={clsx(
                        'h-10 rounded-xl border text-xs font-semibold',
                        Math.abs(targetArea - s.target) < 0.008
                          ? 'border-white bg-white/20'
                          : 'border-white/20 bg-black/30',
                      )}
                      onClick={() => {
                        setTargetArea(s.target)
                        setMinArea(s.min)
                        void saveColor({
                          target_area: s.target,
                          min_area: s.min,
                          too_close: Math.max(s.target + 0.02, s.target * 1.8),
                        })
                      }}
                    >
                      {s.label}
                    </button>
                  ))}
                </div>
                <label className="mb-3 flex flex-col gap-2">
                  <div className="flex justify-between text-sm">
                    <span>Цільовий розмір у кадрі</span>
                    <span>~{(targetArea * 100).toFixed(1)}%</span>
                  </div>
                  <input
                    type="range"
                    min={15}
                    max={150}
                    step={1}
                    value={Math.round(targetArea * 1000)}
                    onPointerDown={() => beginDrag('color-area')}
                    onTouchStart={() => beginDrag('color-area')}
                    onChange={(e) =>
                      setTargetArea(Number(e.target.value) / 1000)
                    }
                    onPointerUp={(e) => {
                      const v = Number(e.currentTarget.value) / 1000
                      setTargetArea(v)
                      void saveColor({
                        target_area: v,
                        too_close: Math.max(v + 0.02, v * 1.8),
                      })
                      endDrag()
                    }}
                    onTouchEnd={(e) => {
                      const v = Number(e.currentTarget.value) / 1000
                      setTargetArea(v)
                      void saveColor({
                        target_area: v,
                        too_close: Math.max(v + 0.02, v * 1.8),
                      })
                      endDrag()
                    }}
                  />
                  <div className="flex justify-between text-[11px] text-white/45">
                    <span>дальше / дрібніше</span>
                    <span>ближче / більше</span>
                  </div>
                </label>
                <label className="mb-3 flex flex-col gap-2">
                  <div className="flex justify-between text-sm">
                    <span>Мін. розмір (відсік шуму)</span>
                    <span>~{(minArea * 100).toFixed(2)}%</span>
                  </div>
                  <input
                    type="range"
                    min={5}
                    max={500}
                    step={5}
                    value={Math.round(minArea * 100000)}
                    onPointerDown={() => beginDrag('color-min')}
                    onTouchStart={() => beginDrag('color-min')}
                    onChange={(e) =>
                      setMinArea(Number(e.target.value) / 100000)
                    }
                    onPointerUp={(e) => {
                      const v = Number(e.currentTarget.value) / 100000
                      setMinArea(v)
                      void saveColor({ min_area: v })
                      endDrag()
                    }}
                    onTouchEnd={(e) => {
                      const v = Number(e.currentTarget.value) / 100000
                      setMinArea(v)
                      void saveColor({ min_area: v })
                      endDrag()
                    }}
                  />
                </label>
                <label className="mb-3 flex flex-col gap-2">
                  <div className="flex justify-between text-sm">
                    <span>Пошук FWD/REV (с)</span>
                    <span>{searchFwd.toFixed(2)}</span>
                  </div>
                  <input
                    type="range"
                    min={20}
                    max={120}
                    step={5}
                    value={Math.round(searchFwd * 100)}
                    onPointerDown={() => beginDrag('color-search')}
                    onTouchStart={() => beginDrag('color-search')}
                    onChange={(e) =>
                      setSearchFwd(Number(e.target.value) / 100)
                    }
                    onPointerUp={(e) => {
                      const v = Number(e.currentTarget.value) / 100
                      setSearchFwd(v)
                      void saveColor({ search_fwd_s: v, search_rev_s: v })
                      endDrag()
                    }}
                    onTouchEnd={(e) => {
                      const v = Number(e.currentTarget.value) / 100
                      setSearchFwd(v)
                      void saveColor({ search_fwd_s: v, search_rev_s: v })
                      endDrag()
                    }}
                  />
                </label>
                <button
                  type="button"
                  className={clsx(
                    'h-12 w-full rounded-xl border-2 text-base font-bold',
                    aiRunning
                      ? 'border-amber-300 bg-amber-700/90'
                      : 'border-emerald-300 bg-emerald-700/90',
                  )}
                  onClick={() => setAiRunning(!aiRunning)}
                >
                  {aiRunning ? 'ПАУЗА' : 'СТАРТ'}
                </button>
              </div>
            )}

            {mode === 'line' && (
              <div className="rounded-2xl border border-amber-400/30 bg-amber-950/30 p-3">
                <div className="mb-3 text-sm font-semibold">LINE — смуга</div>
                <p className="mb-3 text-xs text-white/60">
                  Donkey scan-band. Налаштуй SCAN_Y, потім СТАРТ.
                </p>
                <label className="mb-3 flex flex-col gap-2">
                  <div className="flex justify-between text-sm">
                    <span>SCAN_Y</span>
                    <span>{Math.round(scanY * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min={20}
                    max={90}
                    step={1}
                    value={Math.round(scanY * 100)}
                    onPointerDown={() => beginDrag('line-scan')}
                    onTouchStart={() => beginDrag('line-scan')}
                    onChange={(e) => setScanY(Number(e.target.value) / 100)}
                    onPointerUp={(e) => {
                      const v = Number(e.currentTarget.value) / 100
                      setScanY(v)
                      void saveLine({ scan_y: v })
                      endDrag()
                    }}
                    onTouchEnd={(e) => {
                      const v = Number(e.currentTarget.value) / 100
                      setScanY(v)
                      void saveLine({ scan_y: v })
                      endDrag()
                    }}
                  />
                </label>
                <button
                  type="button"
                  className={clsx(
                    'h-12 w-full rounded-xl border-2 text-base font-bold',
                    aiRunning
                      ? 'border-amber-300 bg-amber-700/90'
                      : 'border-emerald-300 bg-emerald-700/90',
                  )}
                  onClick={() => setAiRunning(!aiRunning)}
                >
                  {aiRunning ? 'ПАУЗА' : 'СТАРТ'}
                </button>
              </div>
            )}

            <div className="rounded-2xl border border-white/15 bg-white/5 p-3">
              <div className="mb-2 text-sm font-semibold">
                Тест розвороту (зірочка)
              </div>
              <p className="mb-3 text-xs text-white/60">
                Еталон: 1 зірочка = 90° (L↑ R↓ L↑ R↓). 180° = 2×, 270° = 3×,
                360° = 4×. ← / → задають стартовий бік. Потужність = повзунок.
                «с / 90°» — таймінг однієї зірочки.
              </p>
              <label className="mb-3 flex flex-col gap-2">
                <div className="flex justify-between text-sm">
                  <span>с / 90°</span>
                  <span>{turnS90.toFixed(2)}</span>
                </div>
                <input
                  type="range"
                  min={40}
                  max={250}
                  step={5}
                  value={Math.round(turnS90 * 100)}
                  onPointerDown={() => beginDrag('turn')}
                  onTouchStart={() => beginDrag('turn')}
                  onChange={(e) => setTurnS90(Number(e.target.value) / 100)}
                  onPointerUp={(e) => {
                    const v = Number(e.currentTarget.value) / 100
                    setTurnS90(v)
                    void persistTurn(v)
                    endDrag()
                  }}
                  onTouchEnd={(e) => {
                    const v = Number(e.currentTarget.value) / 100
                    setTurnS90(v)
                    void persistTurn(v)
                    endDrag()
                  }}
                />
              </label>
              <div className="mb-2 grid grid-cols-4 gap-2">
                {[90, 180, 270, 360].map((d) => (
                  <button
                    key={`L${d}`}
                    type="button"
                    className="h-10 rounded-xl border border-emerald-300/50 bg-emerald-900/50 text-xs font-bold"
                    onClick={() => void runTurnTest(d, 'left')}
                  >
                    ←{d}°
                  </button>
                ))}
              </div>
              <div className="mb-3 grid grid-cols-4 gap-2">
                {[90, 180, 270, 360].map((d) => (
                  <button
                    key={`R${d}`}
                    type="button"
                    className="h-10 rounded-xl border border-sky-300/50 bg-sky-900/50 text-xs font-bold"
                    onClick={() => void runTurnTest(d, 'right')}
                  >
                    {d}°→
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="h-11 w-full rounded-xl border-2 border-violet-300/70 bg-violet-800/80 text-sm font-bold"
                onClick={() => void runTurnTest(90, 'left', 'star')}
              >
                ЗІРОЧКА 90° (L↑ R↓ L↑ R↓)
              </button>
            </div>

            <div className="rounded-2xl border border-white/15 bg-white/5 p-3">
              <div className="mb-3 text-sm font-semibold">Камера / стрім</div>
              <p className="mb-3 text-xs text-white/60">
                Роздільність перезапускає камеру. Зум 1.0 = повний кут.
              </p>
              <label className="mb-3 flex flex-col gap-2">
                <div className="flex justify-between text-sm">
                  <span>Роздільність</span>
                  <span>
                    {cam.w}×{cam.h}
                  </span>
                </div>
                <select
                  className="h-10 rounded-xl border border-white/20 bg-slate-950/70 px-3 text-sm"
                  value={sizeKey}
                  onChange={(e) => {
                    const [w, h] = e.target.value.split('x').map(Number)
                    void saveCam({ w, h })
                  }}
                >
                  {sizes.map((s) => (
                    <option key={`${s.w}x${s.h}`} value={`${s.w}x${s.h}`}>
                      {s.label || `${s.w}×${s.h}`}
                    </option>
                  ))}
                </select>
              </label>
              <label className="mb-3 flex flex-col gap-2">
                <div className="flex justify-between text-sm">
                  <span>FPS</span>
                  <span>{cam.fps}</span>
                </div>
                <select
                  className="h-10 rounded-xl border border-white/20 bg-slate-950/70 px-3 text-sm"
                  value={cam.fps}
                  onChange={(e) => void saveCam({ fps: Number(e.target.value) })}
                >
                  {fpsChoices.map((f) => (
                    <option key={f} value={f}>
                      {f} fps
                    </option>
                  ))}
                </select>
              </label>
              <label className="mb-3 flex flex-col gap-2">
                <div className="flex justify-between text-sm">
                  <span>Якість JPEG</span>
                  <span>{quality}</span>
                </div>
                <input
                  type="range"
                  min={30}
                  max={90}
                  step={1}
                  value={quality}
                  onPointerDown={() => beginDrag('cam-q')}
                  onTouchStart={() => beginDrag('cam-q')}
                  onChange={(e) => setQuality(Number(e.target.value))}
                  onPointerUp={(e) => {
                    const v = Number(e.currentTarget.value)
                    setQuality(v)
                    void saveCam({ quality: v })
                    endDrag()
                  }}
                  onTouchEnd={(e) => {
                    const v = Number(e.currentTarget.value)
                    setQuality(v)
                    void saveCam({ quality: v })
                    endDrag()
                  }}
                />
              </label>
              <label className="mb-1 flex flex-col gap-2">
                <div className="flex justify-between text-sm">
                  <span>Зум / кут</span>
                  <span>×{zoom.toFixed(1)}</span>
                </div>
                <input
                  type="range"
                  min={10}
                  max={25}
                  step={1}
                  value={Math.round(zoom * 10)}
                  onPointerDown={() => beginDrag('cam-z')}
                  onTouchStart={() => beginDrag('cam-z')}
                  onChange={(e) => setZoom(Number(e.target.value) / 10)}
                  onPointerUp={(e) => {
                    const v = Number(e.currentTarget.value) / 10
                    setZoom(v)
                    void saveCam({ zoom: v })
                    endDrag()
                  }}
                  onTouchEnd={(e) => {
                    const v = Number(e.currentTarget.value) / 10
                    setZoom(v)
                    void saveCam({ zoom: v })
                    endDrag()
                  }}
                />
                <div className="flex justify-between text-[11px] text-white/45">
                  <span>ширше</span>
                  <span>ближче</span>
                </div>
              </label>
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
                  onPointerDown={() => beginDrag('sound-vol')}
                  onTouchStart={() => beginDrag('sound-vol')}
                  onChange={(e) => setVol(Number(e.target.value))}
                  onPointerUp={(e) => {
                    const v = Number(e.currentTarget.value)
                    setVol(v)
                    void persistSound(v, hz)
                    endDrag()
                  }}
                  onTouchEnd={(e) => {
                    const v = Number(e.currentTarget.value)
                    setVol(v)
                    void persistSound(v, hz)
                    endDrag()
                  }}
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
                  onPointerDown={() => beginDrag('sound-hz')}
                  onTouchStart={() => beginDrag('sound-hz')}
                  onChange={(e) =>
                    setHz(Math.round(Number(e.target.value) / 10) * 10)
                  }
                  onPointerUp={(e) => {
                    const v = Math.round(Number(e.currentTarget.value) / 10) * 10
                    setHz(v)
                    void persistSound(vol, v)
                    endDrag()
                  }}
                  onTouchEnd={(e) => {
                    const v = Math.round(Number(e.currentTarget.value) / 10) * 10
                    setHz(v)
                    void persistSound(vol, v)
                    endDrag()
                  }}
                />
              </label>
              <button
                type="button"
                className="h-11 w-full rounded-xl border-2 border-sky-300/70 bg-sky-700/80 font-bold"
                onClick={() => void testSound()}
              >
                ТЕСТ ЗВУКУ
              </button>
            </div>
          </div>
        </div>
      </aside>
    </>
  )
}
