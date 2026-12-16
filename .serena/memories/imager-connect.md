# Raspberry Pi Connect

**Рішення користувача (2026-12-14):** увімкнути — потрібен віддалений екран.

У Imager:
1. Enable Raspberry Pi Connect = On
2. Open Raspberry Pi Connect → увійти в Raspberry Pi ID → Create auth key and launch Raspberry Pi Imager
3. Токен має підставитись (або вставити вручну з Having trouble?)
4. Після запису образу: Pi має вийти в інтернет **до закінчення терміну auth key** (personal ~6 годин)

Статус Imager: Enable On, Waiting for token — користувач має завершити sign-in у браузері.

SSH лишаємо увімкненим паралельно. Connect не замінює локальний SSH для DonkeyCar-роботи.
