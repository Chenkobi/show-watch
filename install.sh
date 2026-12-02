#!/bin/sh
# Show Watch 2.6 (עדכון 9) — התקנה על ה-UGREEN
set -e
cd "$(dirname "$0")"
echo "=== Show Watch 2.6 (עדכון 9) ==="
if ! grep -q '^TELEGRAM_TOKEN=.\+' .env 2>/dev/null; then
  printf "הדבק את ה-token של הבוט ולחץ Enter: "
  read TOKEN
  sed "s|^TELEGRAM_TOKEN=.*|TELEGRAM_TOKEN=$TOKEN|" .env.example > .env
  echo "נשמר."
fi
echo ">> וודא ששלחת /start לבוט בטלגרם (אם עוד לא — שלח עכשיו)"
mkdir -p data
rm -f data/show_watch.py  # התקנה ידנית גוברת על עדכון עצמי ישן
sudo docker compose up -d --build
echo ">> מחכה 40 שניות ומציג לוג..."
sleep 40
sudo docker logs --tail 15 show-watch
echo "=== אם הגיעה הודעה 'הסוכן פעיל ✅' בטלגרם — הכל עובד ==="
