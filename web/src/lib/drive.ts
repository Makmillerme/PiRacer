export type DriveMode = 'manual' | 'color' | 'line'

export function nextDriveMode(mode: DriveMode): DriveMode {
  if (mode === 'manual') return 'color'
  if (mode === 'color') return 'line'
  return 'manual'
}

export function driveModeLabel(mode: DriveMode): string {
  if (mode === 'line') return 'LINE'
  if (mode === 'color') return 'COLOR'
  return 'MAN'
}

export type CamSettings = {
  w: number
  h: number
  fps: number
  quality: number
  zoom: number
  sizes?: { w: number; h: number; label: string }[]
  fps_choices?: number[]
}

export type ColorSettings = {
  preset: string
  hsv_lo1: number[]
  hsv_hi1: number[]
  hsv_lo2: number[]
  hsv_hi2: number[]
  min_area: number
  target_area: number
  too_close: number
  thr_approach: number
  thr_back: number
  search_fwd_s: number
  search_rev_s: number
  search_max_cycles: number
}

export type LineSettings = {
  hsv_lo: number[]
  hsv_hi: number[]
  scan_y: number
  scan_h: number
  conf_min: number
  kp: number
  thr_min: number
  thr_max: number
  thr_step: number
}

export type SharedSettings = {
  power: number // 0..1 from server
  mode: DriveMode
  ai_running?: boolean
  stop_cm?: number
  cam?: CamSettings
  color?: ColorSettings
  line?: LineSettings
  color_presets?: string[]
  sound?: {
    duty: number
    dither_hz: number
  }
}

export const COLOR_PRESET_OPTIONS = [
  { id: 'red', label: 'Червоний' },
  { id: 'blue', label: 'Синій' },
  { id: 'green', label: 'Зелений' },
  { id: 'yellow', label: 'Жовтий' },
  { id: 'white', label: 'Білий' },
] as const

export const CAM_SIZE_FALLBACK = [
  { w: 320, h: 240, label: '320×240' },
  { w: 480, h: 360, label: '480×360' },
  { w: 640, h: 480, label: '640×480' },
  { w: 800, h: 600, label: '800×600' },
  { w: 1280, h: 720, label: '1280×720' },
]

export const CAM_FPS_FALLBACK = [10, 15, 20, 24, 30]

export const defaultColorSettings = (): ColorSettings => ({
  preset: 'red',
  hsv_lo1: [0, 90, 70],
  hsv_hi1: [10, 255, 255],
  hsv_lo2: [170, 90, 70],
  hsv_hi2: [180, 255, 255],
  min_area: 0.0001,
  target_area: 0.045,
  too_close: 0.09,
  thr_approach: 0.75,
  thr_back: -0.45,
  search_fwd_s: 0.55,
  search_rev_s: 0.55,
  search_max_cycles: 12,
})

export const defaultLineSettings = (): LineSettings => ({
  hsv_lo: [0, 0, 0],
  hsv_hi: [180, 80, 90],
  scan_y: 0.62,
  scan_h: 0.12,
  conf_min: 800,
  kp: 1.35,
  thr_min: 0.55,
  thr_max: 0.95,
  thr_step: 0.04,
})

/** Drive intent only — power/mode live on the server. */
export function buildDriveCmd(opts: {
  t: number
  s: number
  hardStop?: boolean
}): string {
  let cmd = `t=${opts.t};s=${opts.s}`
  if (opts.hardStop) cmd += ';b=1'
  return cmd
}

export function powerToPct(power: number): number {
  const pct = power > 1 ? power : power * 100
  return Math.max(10, Math.min(100, Math.round(pct / 10) * 10))
}

export function volToDuty(vol: number): number {
  const t = Math.max(1, Math.min(100, vol)) / 100
  return 0.05 + t * (0.2 - 0.05)
}

export function dutyToVol(duty: number): number {
  const v = Math.round(((duty - 0.05) / (0.2 - 0.05)) * 100)
  return Math.max(1, Math.min(100, v))
}
