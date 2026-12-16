# Апаратне забезпечення

## Підтверджено на живій системі (SSH 2026-12-14)
- **SoC:** Raspberry Pi 4 Model B Rev 1.4
- **Камера:** OV5647 (5 MPx class), CSI, `rpicam-hello` бачить; тест `/tmp/camtest.jpg` OK (640×480)
  - Режими до **62.5 fps @ 640×480** — добре для line follower
- **USB boot:** Transcend JetFlash на USB3
- **I2C:** `dtparam=i2c_arm=on`, шина `/dev/i2c-1` **порожня** зараз — PCA9685 (0x40) / OLED / ADS1115 не відповідають → майже напевно **HAT без живлення від 18650** (лише USB-C на Pi)
- **ПЗ:** OpenCV 4.10, Picamera2, numpy — встановлені; user у групах `video,i2c,gpio`

## Комплект Waveshare PiRacer (з ТТХ)
Див. `mem:kit-specs`: MG996R, 2×37-520 1:10 740RPM, OLED 128×32, 3×18650, карта 3×2 м, геймпад.

## Хост
Windows 11, Ethernet ICS → Pi `192.168.137.150`. Робота по кабелю.
