# Vision FOV + hard obstacle brake (2026-12-14)

Capture 1280x720, corridor geometry in vision_geometry.py.

**Obstacle stop:** was `coast` on ai_block → rolled into objects. Now `hard_brake()` same as STOP when obstacle + (ai|come) + not reversing. Hit debounce hits>=1.

Allows smaller stop_cm safely.