# The website. It uses the workspace packages and reads content/ while running, so the whole
# repository is the build context. From the repository root:
#   docker build -f apps/web/Dockerfile --build-arg HEIMDALL_API_URL=http://api:8080 -t heimdall-web .

FROM node:24.11.1-trixie-slim@sha256:4623e8ac1eb5f35b0a91b85424283c1b97a416a77375dfa6a2e9bfb0b2c351c9 AS base
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

FROM base AS build
RUN npm install --global pnpm@11.19.0
COPY . .
RUN pnpm install --frozen-lockfile
# These are written into the built pages, so they are needed here as well as when running.
ARG HEIMDALL_API_URL
ARG HEIMDALL_SITE_URL
RUN test -n "$HEIMDALL_API_URL" || { echo 'Set HEIMDALL_API_URL for the build'; exit 1; }
RUN pnpm typecheck && pnpm --filter @heimdall/web build

FROM base
ENV NODE_ENV=production
COPY --from=build /app /app
RUN chown -R node:node apps/web/.next
USER node
# The pages read ../../content from here.
WORKDIR /app/apps/web
EXPOSE 3000
# Listens on PORT, or 3000. Run without pnpm, so that the stop signal reaches the server.
CMD ["node_modules/.bin/next", "start"]
