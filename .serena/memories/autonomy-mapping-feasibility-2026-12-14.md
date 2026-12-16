# Autonomy / mapping recommendation (2026-12-14)

**Best approach for PiRacer (Pi4 + OV5647):**
1. Now: explore mode = obstacle-avoid + wall-follow/coverage (Roomba classic) on existing vision
2. Parallel: 2D occupancy grid in UI from pose estimate (wheel odometry if available + visual cues) — rough map
3. Later for real map: add cheap 2D LiDAR (or OAK-D depth) + occupancy SLAM (nav2-style / simple grid SLAM)

Avoid pure monocular ORB-SLAM as primary — fragile indoors on this car.

User asked «який найкращий підхід» — answered, not implementing yet.