export type DriveMode = 'manual' | 'line'

export function nextDriveMode(mode: DriveMode): DriveMode {
  return mode === 'manual' ? 'line' : 'manual'
}

export function driveModeLabel(mode: DriveMode): string {
  if (mode === 'line') return 'LINE'
  return 'MAN'
}

export type SharedSettings = {
  power: number // 0..1 from server
  mode: DriveMode
  stop_cm?: number
  sound?: {
    duty: number
    dither_hz: number
  }
}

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
