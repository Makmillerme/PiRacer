# План: завантаження з USB-флешки (без microSD-рідера і без HDMI)

Pi 4 підтримує USB-MSD boot. Дефолтний BOOT_ORDER `0xf41`: спочатку SD, потім USB. Тому **microSD треба вийняти**, інакше завантажиться стара ОС з невідомим паролем.

## Кроки на Windows
1. Встановити Raspberry Pi Imager: https://www.raspberrypi.com/software/
2. Вставити USB-флешку в ноутбук (усі дані на ній будуть стерті).
3. Imager:
   - Device: Raspberry Pi 4
   - OS (вибір у Imager 2.0.12, 2026-12-14): **Raspberry Pi OS (64-bit)** — Debian Trixie Desktop (Recommended). DonkeyCar 5.4 офіційно хоче 64-bit Trixie. **Не** брати 32-bit і **не** Legacy 32-bit Bookworm.
   - Storage: саме флешка (перевірити літеру диска).
4. Edit Settings / OS Customisation:
   - Hostname: **`piracer`** (обрано 2026-12-14). SSH: `ssh <user>@piracer.local`
   - Username/password: відомий користувачу (не писати в memories/git)
   - Wi-Fi: домашній SSID
   - Enable SSH: password authentication
   - Locale/timezone за потреби
5. Write → дочекатися Verify.
6. Безпечно вийняти флешку з ноутбука.
7. На Pi: вимкнути живлення, **вийняти microSD**, вставити флешку в **синій USB 3.0** порт Pi 4.
8. Живлення: USB-C від ноутбука або штатне HAT OK для SSH; мотори — лише з батареями PiRacer.
9. Чекати 1–3 хв (перший boot довгий). Зелений ACT має блимати.
10. З PowerShell: `ping raspberrypi.local` або `ping 192.168.137.x` через ICS; потім `ssh <user>@raspberrypi.local` з паролем з Imager.

## Після успіху
- Стару microSD зберігати як бекап/не чіпати.
- Для гонок на трасі флешка менш стійка до вібрації — пізніше, з рідером, клонувати систему на SD.
- Далі `mem:software-plan`.
