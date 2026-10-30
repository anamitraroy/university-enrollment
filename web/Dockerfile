FROM node:20-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
# Reproducible install when a lockfile is committed; plain install on first build.
RUN if [ -f package-lock.json ]; then npm ci; else npm install --no-audit --no-fund; fi
COPY . .

# `make web-test`: docker build --target test, then run it. Not part of the default build.
FROM deps AS test
CMD ["npx", "vitest", "run"]

FROM deps AS build
RUN npm run build

# Unprivileged nginx: runs as a non-root user and listens on 8080. (Last stage = the default target.)
FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
