# Control + AI obstacle stop

- Hard brake: DRV8870 both INx high (`hard_brake`); coast = both low
- UI: PWR 10% steps, STOP distance 20–60cm (default 35), ШІ ON by default
- AI: OpenCV monocular heuristic (floor color vs path fill → est_cm). Not true ToF.
- When mode=ai and forward + est_cm <= stop_cm → hard_brake lock wheels
- Reverse allowed even with obstacle ahead
- Tune STOP slider if false positives/negatives; true cm needs ultrasonic later
