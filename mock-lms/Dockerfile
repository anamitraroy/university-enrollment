FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY lms.py .
RUN useradd --create-home --uid 10003 lms && mkdir /data && chown lms /data
USER lms
VOLUME ["/data"]
EXPOSE 9100
HEALTHCHECK --interval=5s --timeout=3s --retries=10 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:9100/health', timeout=2)"
CMD ["python", "lms.py"]
