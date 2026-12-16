# Блокер 2026-12-14: немає microHDMI

Користувач має лише: USB-C кабель, Ethernet, ноутбук Windows 11.

## Що НЕ працює з цим набором
- **Network Install (Shift):** потрібні HDMI0 + клавіатура. USB-C на Pi 4 — це живлення/опційний OTG, не DisplayPort/відео. Кабель Type-C в ноутбук не дасть картинку.
- **rpiboot / USB gadget з ноутбука:** на Pi 4B треба спочатку увімкнути RPIBOOT у EEPROM/OTP (GPIO). Без уже існуючого доступу до ОС — недоступно. RNDIS на старій карті вимкнений.
- **PXE/TFTP:** у дефолтному BOOT_ORDER Pi 4 (`0xf41`) немає network boot, лише SD → USB-MSD → repeat.

## Що МОЖНА
1. **Офіційний логін образу Waveshare** (читацька FAQ, не brute-force): user `pi`, password `pi`. Уже не підійшли: raspberry, waveshare, donkey.
2. **OLED** на PiRacer може показувати IP.
3. **USB-флешка:** Raspberry Pi Imager → запис ОС з SSH → вийняти microSD → вставити флешку у USB 3 Pi 4 → SSH через Ethernet. Дефолт BOOT_ORDER після fail SD спробує USB-MSD. На машинці краще потім перенести систему на SD (вібрація).
4. **Коробка Waveshare:** у повному AI Kit у комплектації є **TF card reader**. Шукати в коробці перед покупкою.
5. Як купувати один гаджет: **USB microSD рідер** кращий за microHDMI (хедлес запис через Imager без монітора).

Не brute-force SSH. Не ставити випадковий образ.
