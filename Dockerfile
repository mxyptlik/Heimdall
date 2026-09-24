# Heimdall gateway image (T049). Multi-stage, nonroot runtime, stdlib Node
# base. The upstream DSH checkout and development fixtures are excluded via
# .dockerignore; only the gateway, its workspace dependencies, and the example
# catalog data ship.
#
# Build:  docker build -t heimdall-gateway .
# Run:    docker run --rm -p 8080:8080 \
#           -e DATABASE_URL=postgresql://postgres:pw@host:5432/postgres \
#           -e HEIMDALL_JUDGE=unavailable -e HEIMDALL_ALLOW_FIXTURE=true \
#           -e HEIMDALL_AUTO_MIGRATE=true heimdall-gateway

FROM node:24.11.1-bookworm-slim AS builder
ENV PNPM_HOME=/pnpm
ENV PATH=/pnpm:$PATH
ENV CI=true
RUN corepack enable && corepack prepare pnpm@11.19.0 --activate
WORKDIR /build
# Manifests first so dependency installation is cacheable. The DSH manifest is
# required for frozen-lockfile workspace validation only.
COPY pnpm-workspace.yaml pnpm-lock.yaml package.json tsconfig.base.json tsconfig.json .prettierrc ./
COPY apps/gateway/package.json apps/gateway/tsconfig.json apps/gateway/tsconfig.tests.json apps/gateway/
COPY packages/contracts/package.json packages/contracts/tsconfig.json packages/contracts/
COPY packages/eval-runner/package.json packages/eval-runner/tsconfig.json packages/eval-runner/
COPY packages/testkit/package.json packages/testkit/tsconfig.json packages/testkit/
COPY sdk/typescript/package.json sdk/typescript/tsconfig.json sdk/typescript/
COPY integrations/deepseek-harness/package.json integrations/deepseek-harness/
RUN pnpm install --frozen-lockfile --filter @heimdall/gateway... --filter @heimdall/contracts...
COPY packages ./packages
COPY apps ./apps
COPY data ./data
RUN pnpm --filter @heimdall/contracts gen:check
RUN pnpm --filter @heimdall/gateway typecheck

FROM node:24.11.1-bookworm-slim AS runtime
ENV NODE_ENV=production
ENV HEIMDALL_HOST=0.0.0.0
ENV PORT=8080
WORKDIR /app
COPY --from=builder /build/node_modules ./node_modules
COPY --from=builder /build/package.json ./package.json
COPY --from=builder /build/pnpm-workspace.yaml ./pnpm-workspace.yaml
COPY --from=builder /build/tsconfig.base.json ./tsconfig.base.json
COPY --from=builder /build/tsconfig.json ./tsconfig.json
COPY --from=builder /build/packages ./packages
COPY --from=builder /build/apps ./apps
COPY --from=builder /build/data ./data
USER node
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:'+(process.env.PORT||8080)+'/health/ready').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "apps/gateway/dist/main.js", "serve"]
