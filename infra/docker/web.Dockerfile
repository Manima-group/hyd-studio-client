# HYD Studio web app (Next.js standalone output).
FROM node:22-bookworm-slim AS deps
WORKDIR /app
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:22-bookworm-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
ARG NEXT_PUBLIC_TECH_CREDIT
ENV NEXT_PUBLIC_TECH_CREDIT=${NEXT_PUBLIC_TECH_CREDIT}
COPY --from=deps /app/node_modules ./node_modules
COPY apps/web ./
RUN npm run build

FROM node:22-bookworm-slim AS run
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN useradd --create-home --uid 10001 hyd
COPY --from=build --chown=hyd:hyd /app/.next/standalone ./
COPY --from=build --chown=hyd:hyd /app/.next/static ./.next/static
COPY --from=build --chown=hyd:hyd /app/public ./public
USER hyd
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD node -e "fetch('http://localhost:3000/login').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "server.js"]
