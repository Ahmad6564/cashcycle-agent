# CashCycle web (Next.js 14, App Router). Dev-oriented: the demo runs with
# hot reload via `docker compose up`.
FROM node:20-alpine

ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /app

COPY package.json package-lock.json* ./
RUN npm install --no-audit --no-fund

COPY . .

EXPOSE 3000
HEALTHCHECK --interval=10s --timeout=3s --start-period=40s --retries=10 \
    CMD wget -qO- http://localhost:3000/ >/dev/null || exit 1

CMD ["npm", "run", "dev"]
