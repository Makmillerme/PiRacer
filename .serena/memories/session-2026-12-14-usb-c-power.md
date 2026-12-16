# 2026-12-14 — живлення USB-C + Ethernet

Користувач вимкнув штатне живлення PiRacer, живить Pi 4 USB-C від ноутбука, Ethernet RJ-45—RJ-45, microSD у слоті.

Перевірка з хоста:
- ping raspberrypi.local OK (IPv6 fe80::7f42:7851:9c46:8469%17)
- TcpTest :22 True
- ICS Ethernet 192.168.137.1, сусід 192.168.137.247 MAC E4-5F-01-4B-FC-BD
- USB gadget/RNDIS не з’явився
- ssh BatchMode pi@raspberrypi.local → Permission denied (publickey,password)

Висновок: плата завантажена зі старої карти, SSH чекає пароль. Type-C не відкриває карту як диск. Наступне: користувач вводить `ssh pi@192.168.137.247` і один раз пароль з FAQ Waveshare (`pi`).
