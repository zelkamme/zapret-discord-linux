# zapret-discord-linux

Автоматическая установка **zapret (`nfqws` v72.13)** для обхода блокировок **Discord (текст, голос, демка экрана)** и **YouTube** на Linux с низким прямым пингом (**25–42 мс** вместо VPN).

Главная фишка — **полная совместимость с системными TUN VPN** (`Clash Verge`, `ClashVergeAI`, `mihomo`, `sing-box` и др.):
- Автоматически прописывает `ip rule pref 8000 fwmark 0x40000000/0x40000000 lookup main` + `--bind-fix4`, чтобы desync-пакеты `nfqws` не перехватывались обратно в TUN-интерфейс VPN.
- Автоматически исключает IP-адреса твоих VPN-серверов из `nftables` (`priority 300`, только первые 12 пакетов потока — нулевая нагрузка на медиапоток).
- Сам перебирает **10 проверенных стратегий** (`ALT4`, `ALT6`, `general`, `ALT2`, `FAKE TLS AUTO`, `ALT`, `SIMPLE FAKE`, `MULTIDISORDER`, `SPLIT2+BADSEQ`, `DISORDER2+MD5SIG`) напрямую на твоём провайдере и выбирает рабочую.
- При наличии `/etc/clash-verge-ai/config.yaml` (или `/etc/mihomo/config.yaml`) сам добавляет `DIRECT`-правила для Discord (+ YouTube, если он тоже пробился), чтобы они шли напрямую через локальный `zapret`, а весь остальной трафик остался в VPN.
- Поднимает `systemd`-сервис `zapret-discord.service` в автозапуск (~600 КБ RAM) и включает `TCP BBR`.

---

## Требования

- Linux (`x86_64` или `arm64`): Fedora / Nobara, Arch / CachyOS, Ubuntu / Debian
- `nftables`, `python3`, `curl`, `tar`, `iproute2` (на современных дистрибутивах обычно уже стоят)
- Для автопатча Clash/mihomo — `python3-pyyaml` (`sudo dnf install python3-pyyaml` / `sudo apt install python3-yaml`)

---

## Установка

```bash
git clone https://github.com/zelkamme/zapret-discord-linux.git
cd zapret-discord-linux
sudo ./install.sh
```

Скрипт сам:
1. Скачает бинарник `nfqws` (`bol-van/zapret v72.13`) под твою архитектуру.
2. Определит твой сетевой интерфейс выхода в интернет (`enp5s0` / `wlan0` / `eth0`).
3. Протестирует 10 стратегий против `discord.com`, `cdn.discordapp.com` и `youtube.com` и закрепит рабочую.
4. Настроит `nftables`, `ip rule`, `systemd`-сервис `zapret-discord.service` и (если найден Clash/mihomo) добавит `DIRECT`-маршруты для Discord.

После установки **полностью закрой и снова открой Discord / Vesktop** (чтобы сбросить старые сокеты).

---

## Полезные флаги

```bash
# Установить только zapret без изменения конфига Clash/mihomo:
sudo ./install.sh --no-clash

# Указать свой интерфейс или путь к конфигу Clash вручную:
sudo ./install.sh --iface wlan0 --clash-config /etc/mihomo/config.yaml

# Исключить дополнительные IP (например, свой VPN-сервер) из zapret:
sudo ./install.sh --exclude-ips 1.2.3.4,5.6.7.8

# Полностью удалить zapret-discord и откатить конфиг Clash из бэкапа:
sudo ./install.sh --uninstall
```

---

## Проверка и управление

```bash
# Проверить статус сервиса:
systemctl status zapret-discord

# Проверить, что Discord открывается напрямую (<100 мс):
curl -4 -sS -o /dev/null -w "HTTP=%{http_code} time=%{time_total}s\n" https://discord.com/api/v10/gateway

# Посмотреть счётчики пакетов в nftables:
sudo nft list table inet zapret_discord

# Логи:
journalctl -u zapret-discord -n 50 --no-pager
```

### Совет для Vesktop (Flatpak / Linux)

Если используешь **Vesktop** вместе с VPN или несколькими сетевыми интерфейсами (например, Wi-Fi хотспот), в настройках Vesktop включи `WebRTC IP Handling Policy` → `default_public_interface_only` (или в `~/.var/app/dev.vencord.Vesktop/config/vesktop/settings.json` задай `"webRTCIPHandlingPolicy": "default_public_interface_only"`) и перезапусти клиент.

---

## Благодарности

- [bol-van/zapret](https://github.com/bol-van/zapret) — ядро `nfqws`
- [Flowseal/zapret-discord-youtube](https://github.com/Flowseal/zapret-discord-youtube) — стратегии и списки доменов/фейков
