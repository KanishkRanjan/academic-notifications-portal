FROM node:22-slim AS build
WORKDIR /app
COPY frontend/package*.json ./
COPY frontend/scripts/copy-pdf-assets.mjs ./scripts/copy-pdf-assets.mjs
RUN npm ci --no-audit --no-fund
COPY frontend ./
ENV NEXT_TELEMETRY_DISABLED=1 DJANGO_ORIGIN=http://backend:8100
RUN npm run build
FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 DJANGO_ORIGIN=http://backend:8100
COPY --from=build --chown=node:node /app ./
USER node
EXPOSE 3100
CMD ["./node_modules/.bin/next", "start", "--hostname", "0.0.0.0", "--port", "3100"]
