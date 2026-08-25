#!/usr/bin/env bash
# Установка бота на чистый сервер Ubuntu 24.04.
# Запускать от root одной командой — см. README.
# Скрипт можно запускать повторно: он обновит код и перезапустит бота.

set -euo pipefail

REPO="${REPO:-https://github.com/yyaroslav5522-cloud/briefing-bot.git}"
DIR="/opt/briefing-bot"
SERVICE="briefing-bot"

say() { printf "\n\033[1m== %s\033[0m\n" "$*"; }
ask() {
  local var="$1" prompt="$2" default="${3:-}" value=""
  if [ -n "$default" ]; then
    read -r -p "$prompt [$default]: " value </dev/tty || true
    value="${value:-$default}"
  else
    read -r -p "$prompt: " value </dev/tty || true
  fi
  printf -v "$var" '%s' "$value"
}

if [ "$(id -u)" -ne 0 ]; then
  echo "Запускать нужно от root. Наберите: sudo -i, потом повторите команду."
  exit 1
fi

say "1/6 Системные пакеты"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git ca-certificates curl >/dev/null
echo "готово"

say "2/6 Российские корневые сертификаты"
for name in russian_trusted_root_ca russian_trusted_sub_ca; do
  if curl -fsS "https://gu-st.ru/content/Other/doc/${name}.cer" \
      -o "/usr/local/share/ca-certificates/${name}.crt"; then
    echo "  скачан ${name}"
  else
    echo "  не удалось скачать ${name} — если выберете GigaChat, он может не подключиться"
  fi
done
update-ca-certificates >/dev/null 2>&1 || true
echo "готово"

say "3/6 Код бота"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  git clone --depth 1 "$REPO" "$DIR"
fi
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install -q --upgrade pip
"$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt"
echo "готово"

say "4/6 Секреты"
if [ -f "$DIR/.env" ]; then
  echo "Файл .env уже есть — оставляю как есть."
  echo "Чтобы задать заново: rm $DIR/.env и запустите скрипт снова."
else
  echo "Сейчас спрошу ключи. Они попадут только в файл на этом сервере."
  echo
  ask TG_TOKEN   "Токен бота Telegram"
  ask TG_CHAT    "Ваш chat_id"
  ask TT_TOKEN   "Токен TickTick"
  ask IC_USER    "Apple ID (почта)"
  ask IC_PASS    "Пароль приложения Apple"
  ask IC_CAL     "Календарь для новых встреч (пусто = первый)" ""
  ask DEF_LIST   "Список TickTick по умолчанию" "Личное"
  echo
  echo "Нейросеть: gigachat (проще) или yandexgpt, или off (только правила)"
  ask LLM        "Провайдер" "gigachat"
  GIGA_KEY=""; YA_KEY=""; YA_FOLDER=""
  case "$LLM" in
    gigachat)  ask GIGA_KEY  "Authorization key GigaChat" ;;
    yandexgpt) ask YA_KEY    "API-ключ Yandex"
               ask YA_FOLDER "folder_id Yandex" ;;
  esac

  umask 077
  cat > "$DIR/.env" <<ENVEOF
TELEGRAM_BOT_TOKEN=$TG_TOKEN
TELEGRAM_CHAT_ID=$TG_CHAT
TICKTICK_ACCESS_TOKEN=$TT_TOKEN
DEFAULT_LIST=$DEF_LIST
ICLOUD_USERNAME=$IC_USER
ICLOUD_APP_PASSWORD=$IC_PASS
ICLOUD_TARGET_CALENDAR=$IC_CAL
DEFAULT_EVENT_MINUTES=60
LLM_PROVIDER=$LLM
GIGACHAT_AUTH_KEY=$GIGA_KEY
GIGACHAT_SCOPE=GIGACHAT_API_PERS
YANDEX_API_KEY=$YA_KEY
YANDEX_FOLDER_ID=$YA_FOLDER
VOICE_ENABLED=false
TIMEZONE=Europe/Moscow
LOG_LEVEL=INFO
ENVEOF
  chmod 600 "$DIR/.env"
  echo "секреты записаны в $DIR/.env, доступ только root"
fi

say "5/6 Автозапуск"
cat > "/etc/systemd/system/${SERVICE}.service" <<UNITEOF
[Unit]
Description=Telegram-бот утреннего брифинга
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$DIR
Environment=PYTHONUNBUFFERED=1
Environment=REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
ExecStart=$DIR/.venv/bin/python $DIR/bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNITEOF
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null 2>&1
systemctl restart "$SERVICE"
echo "служба ${SERVICE} включена, будет подниматься сама после перезагрузки"

say "6/6 Проверка"
sleep 4
if systemctl is-active --quiet "$SERVICE"; then
  echo "Бот работает."
else
  echo "Бот не запустился. Последние строки лога:"
  journalctl -u "$SERVICE" -n 30 --no-pager
  exit 1
fi

echo
echo "Напишите боту в Telegram: /start"
echo "Смотреть лог:      journalctl -u ${SERVICE} -f"
echo "Перезапустить:     systemctl restart ${SERVICE}"
echo "Поправить ключи:   nano ${DIR}/.env  затем systemctl restart ${SERVICE}"
