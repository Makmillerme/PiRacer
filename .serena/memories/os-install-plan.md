# Етап А: Network Install без кардридера

**Статус:** Network Install зараз неможливий — немає microHDMI. Див. `mem:blockers-no-hdmi`.

Raspberry Pi 4 має вбудований мережевий інсталятор (утримувати Shift на діагностичному екрані) — потрібні монітор і клавіатура.

## Передумови
1. Вимкнути живлення, **вийняти microSD** (інсталятор не завантажиться, якщо карта у слоті і на ній є bootable OS).
2. Монітор через **microHDMI → HDMI на HDMI0** (порт ближче до USB-C).
3. USB-клавіатура (і бажано миша).
4. LAN до ноутбука з ICS **або** до роутера (потрібен реальний Інтернет для завантаження Imager).
5. Увімкнути живлення, Shift 3–5 с на діагностиці.
6. Вставити microSD, обрати ос і записати.

## ОС (сумісність DonkeyCar / камера / Waveshare)
Пріоритет: **Raspberry Pi OS (Legacy, 32-bit) Bullseye**. Запас: Raspberry Pi OS Lite 32-bit, якщо Legacy немає в мережевому Imager.
**Не** ставити випадковий образ. Bookworm 64-bit — ризик для legacy camera stack і деяких драйверів PiRacer; уточнювати перед записом, що реально показує Imager.

## OS Customisation до запису
- Hostname: `raspberrypi`
- Username: `pi`
- Password: новий **відомий** користувачу; **не зберігати в git/memories**.
- Wi-Fi SSID/password домашньої мережі.
- Enable SSH: Password authentication.

## Після запису
SSH: `ssh pi@raspberrypi.local` з PowerShell. Далі — `mem:software-plan`.
