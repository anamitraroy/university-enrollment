FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY sis.py .
RUN useradd --create-home --uid 10002 sis && mkdir /data && chown sis /data
USER sis
VOLUME ["/data"]
EXPOSE 9000
HEALTHCHECK --interval=5s --timeout=3s --retries=10 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:9000/health', timeout=2)"
CMD ["python", "sis.py"]
