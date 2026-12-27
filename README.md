# zapret-discord (Windows + Linux)

Автоматическая установка **zapret** для обхода блокировок **Discord (текст, голос, демка экрана)** и **YouTube** с прямым пингом **25–42 мс** (без прогона голоса через VPN).

Работает и на **Windows**, и на **Linux**, включая совместную работу с **Clash Verge / ClashVergeAI / mihomo / TUN VPN**.

---

## 🪟 Установка на Windows (10 / 11)

### Способ 1 — Одна команда в PowerShell (самый быстрый)

Открой **PowerShell** (Win + X → Терминал / PowerShell) и вставь:

```powershell
irm https://raw.githubusercontent.com/zelkamme/zapret-discord-linux/main/windows/install-windows.ps1 -OutFile "$env:TEMP\install-zapret.ps1"; powershell -ExecutionPolicy Bypass -File "$env:TEMP\install-zapret.ps1"
```

Скрипт сам:
1. Запросит права администратора (UAC) и включит TCP timestamps.
2. Скачает свежий официальный [Flowseal/zapret-discord-youtube](https://github.com/Flowseal/zapret-discord-youtube) в `C:\zapret-discord\`.
3. **Сам переберёт 12 стратегий** против `discord.com`, `cdn.discordapp.com` и `youtube.com` и найдёт ту, которая реально работает на твоём провайдере.
4. Поставит её как фоновую **службу Windows (`zapret`)** в автозапуск (без висящего чёрного окна).

> **Важно:** если у тебя сейчас включён системный VPN (Clash Verge / Amnezia / и т.д.), на время подбора стратегии **выключи VPN**, а после установки добавь Discord в `DIRECT` (см. ниже). После установки **полностью закрой Discord в трее (правый клик → Quit Discord) и открой заново**.

### Способ 2 — Через скачивание репозитория

1. Нажми зелёную кнопку **Code → Download ZIP**, распакуй архив (в папку без русских букв, например `C:\temp\`).
2. Запусти двойным кликом **`windows\install-windows.bat`**.

### Если на Windows запущен Clash Verge / mihomo VPN

Чтобы Discord шёл **напрямую в `zapret` (пинг 25–42 мс)**, а весь остальной трафик остался в VPN:
1. В **Clash Verge Rev** открой **Profiles** → правый клик на **Global Merge Profile** → **Edit File**.
2. Вставь содержимое файла [`windows/clash-verge-discord-direct.yaml`](windows/clash-verge-discord-direct.yaml) и сохрани.
3. Перезапусти Discord (через трей → Quit Discord).

### Удаление на Windows

Запусти **`windows\uninstall-windows.bat`** или в PowerShell:
```powershell
powershell -ExecutionPolicy Bypass -File "$env:TEMP\install-zapret.ps1" -Uninstall
```

---

## 🐧 Установка на Linux (Nobara / Fedora / Arch / Ubuntu / Debian)

Полная совместимость с **Clash Verge / ClashVergeAI / mihomo / sing-box TUN VPN**:
- Автоматически добавляет `ip rule pref 8000 fwmark 0x40000000/0x40000000 lookup main` + `--bind-fix4`, чтобы пакеты `nfqws` не перехватывались обратно в TUN-интерфейс VPN.
- Автоматически исключает IP VPN-серверов из `nftables` (`priority 300`, только первые 12 пакетов потока).
- Сам качает `bol-van/zapret v72.13` (`x86_64` / `arm64`), перебирает **10 стратегий**, ставит `systemd`-сервис `zapret-discord.service` (~600 КБ RAM), включает `TCP BBR` и (если найден Clash/mihomo) добавляет `DIRECT`-правила для Discord (+ YouTube).

### Требования (Linux)
- `nftables`, `python3`, `curl`, `tar`, `iproute2`
- Для автопатча Clash/mihomo: `python3-pyyaml` (`sudo dnf install python3-pyyaml` / `sudo apt install python3-yaml`)

### Установка (Linux)

```bash
git clone https://github.com/zelkamme/zapret-discord-linux.git
cd zapret-discord-linux
sudo ./install.sh
```

После установки **полностью перезапусти Discord / Vesktop**.

### Полезные флаги (Linux)

```bash
# Только zapret без изменения конфига Clash/mihomo:
sudo ./install.sh --no-clash

# Указать свой интерфейс или путь к конфигу Clash вручную:
sudo ./install.sh --iface wlan0 --clash-config /etc/mihomo/config.yaml

# Исключить дополнительные IP (например, свой VPN-сервер):
sudo ./install.sh --exclude-ips 1.2.3.4,5.6.7.8

# Полностью удалить zapret-discord и откатить конфиг Clash из бэкапа:
sudo ./install.sh --uninstall
```

### Проверка и управление (Linux)

```bash
systemctl status zapret-discord
curl -4 -sS -o /dev/null -w "HTTP=%{http_code} time=%{time_total}s\n" https://discord.com/api/v10/gateway
sudo nft list table inet zapret_discord
journalctl -u zapret-discord -n 50 --no-pager
```

### Совет для Vesktop (Linux)
В настройках Vesktop включи `WebRTC IP Handling Policy` → `default_public_interface_only` (или в `~/.var/app/dev.vencord.Vesktop/config/vesktop/settings.json` задай `"webRTCIPHandlingPolicy": "default_public_interface_only"`) и перезапусти клиент.

---

## Благодарности

- [bol-van/zapret](https://github.com/bol-van/zapret) — ядро `nfqws` / `winws2`
- [Flowseal/zapret-discord-youtube](https://github.com/Flowseal/zapret-discord-youtube) — Windows-сборка, стратегии и списки
