# Wi-Fi профілі на Pi (NetworkManager)

Додано 2026-12-14 через SSH:
- `OnePlus 15` priority 40 (Imager / netplan)
- `POCO X6 5G` priority 50
- `Tplink_9352` priority 80 (найвищий — пріоритет вдома)

Паролі лише в `secrets/wifi-networks.txt`.
Активний зараз: OnePlus → IP `10.234.185.73`.

Stage B (`scripts/setup_stage_b.py`): Wi-Fi частина OK; apt/packages може ще йти довго через мобільний хотспот.
