# Object detect/track/pursue (asked 2026-12-14)

Mapping postponed. User wants drone-like pursuit + CCTV-style boxes on Pi4+OV5647.

Feasible tiers:
1. Color/blob or OpenCV tracker (CSRT/MOSSE) + center-error steering — light, real-time, best start
2. MobileNet-SSD / similar small detector for persons/objects + boxes — ~5–12 fps on Pi4 @640x480 possible
3. YOLOv8n without accelerator — heavy; Coral USB / Hailo nicer later

Pursue loop: bbox center vs frame center → steer; bbox area → distance proxy → throttle.
Not implementing until user picks tier.