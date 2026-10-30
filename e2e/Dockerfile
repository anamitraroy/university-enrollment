# Playwright's official image: browsers and their system libraries preinstalled, matching
# @playwright/test 1.47.2 in package.json (the two versions must stay identical).
FROM mcr.microsoft.com/playwright:v1.47.2-jammy
WORKDIR /e2e
COPY package.json package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install --no-audit --no-fund; fi
COPY playwright.config.ts ./
COPY tests ./tests
# Run as the image's unprivileged user; results are written to the mounted ./results folder.
RUN mkdir -p results && chown -R pwuser /e2e
USER pwuser
CMD ["npx", "playwright", "test"]
