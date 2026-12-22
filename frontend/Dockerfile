# The web pages. Built with the repository root as context.
FROM node:24-slim AS build
WORKDIR /srv/frontend
ENV NEXT_TELEMETRY_DISABLED=1 IG_STANDALONE=1
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM node:24-slim
WORKDIR /srv/frontend
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node /srv/frontend/.next/standalone ./
COPY --from=build --chown=node /srv/frontend/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
