FROM node:24-bookworm-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 RIFT_STANDALONE=1
COPY package*.json ./
RUN npm ci
COPY app app
COPY components components
COPY lib lib
COPY *.mjs tsconfig.json ./
ARG RIFT_URL=http://api:8000
ENV RIFT_URL=$RIFT_URL
RUN npm run build

FROM node:24-bookworm-slim AS runtime
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node","server.js"]
