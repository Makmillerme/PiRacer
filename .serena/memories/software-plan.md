# Етап Б: софт після SSH

1. `sudo apt update && sudo apt upgrade -y`
2. `sudo raspi-config`: увімкнути **I2C** (OLED + PCA9685) та **Camera**.
3. Python venv, DonkeyCar, Waveshare `piracer-py`.
4. Тести: OLED текст, серво руля, мотор, відеопотік камери.
5. `donkey createcar`, калібрування PWM throttle/steering, збір датасету, тренування, автопілот.

**ОС (корекція Gemini):** DonkeyCar 5.4 — Raspberry Pi OS **64-bit Trixie**; гілка 5.1+ — **Bookworm 64-bit**. Bullseye/Buster 32-bit — лише для DonkeyCar 4.x. Не ставити Legacy 32-bit «для сумісності з камерою» для нового стеку. Waveshare wiki також каже Bookworm. Legacy camera у raspi-config не вмикати (Picamera2).

Працювати покроково, кожна команда для Windows PowerShell або SSH з очікуваним результатом. Не ставити пакети «навмання». Уточнювати версії через Context7 / офіційні docs DonkeyCar і Waveshare перед встановленням.
