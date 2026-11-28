FROM mcr.microsoft.com/playwright/python:v1.48.0-jammy
RUN pip install -q playwright==1.48.0
WORKDIR /app
COPY show_watch.py .
ENV PYTHONUNBUFFERED=1 TZ=Asia/Jerusalem
# אם הסוכן עדכן את עצמו — מריץ את הגרסה שב-/data, אחרת את זו שבאימג'
CMD ["sh", "-c", "[ -f /data/show_watch.py ] && exec python /data/show_watch.py || exec python show_watch.py"]
