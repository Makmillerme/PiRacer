# 2026-12-14 — спроба агента підключитись по SSH

Користувач дав доступ. Створено:
- `scripts/ssh_piracer.py` (paramiko, читає `secrets/piracer-login.txt`)
- ключ хоста `~/.ssh/id_ed25519_piracer` (ще не встановлений на Pi — connect timeout)

На момент спроби Ethernet **Disconnected / 0 bps**, ping `192.168.137.150` timeout, TCP22 false. Раніше користувач уже був у SSH з ручного терміналу.

Після відновлення лінка: встановити ключ + діагностика через `python scripts/ssh_piracer.py`.
