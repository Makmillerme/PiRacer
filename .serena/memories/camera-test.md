# Тест камери 2026-12-14

- Кадр знято: `rpicam-jpeg` 1280×720 → `/tmp/camtest.jpg` на Pi → `captures/camtest.jpg` на хості.
- Камера працює (OV5647).
- Монтаж камери дає кадр догори ногами. Фікс: `rpicam-jpeg --rotation 180` / у OpenCV `cv2.rotate(..., ROTATE_180)`. Підтверджено виправленим `captures/camtest.jpg`.
- Для смуги все одно бажано нахилити камеру вниз на підлогу.
