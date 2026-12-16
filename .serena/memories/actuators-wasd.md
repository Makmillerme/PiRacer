# Actuators (2026-12-14 ~02:58)

## Drive update
- `MAX_THROTTLE = 1.0` in `floor_app.py`
- Motor PCA `0x60` PWM **1500 Hz** (PCA9685 hardware max ≈1526 Hz — cannot go ultrasonic)
- `|throttle|>=0.95` → duty `0xFFFF` full ON
- Channels S3/S4 = 3/4 (DRV8870)

## Symptom
- User: car stands and **buzzes** → PWM reaches drivers, but not enough net motion (stall / fighting / binding)
- INA219 current register ~0 but bus V can sag under drive

## Next hardware checks
1. Lift car: W — чи крутяться обидва колеса в один бік?
2. Якщо в різні — перевернути один моторний конектор H1 або H2
3. Switch ON, connectors seated
