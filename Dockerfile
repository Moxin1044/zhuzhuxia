FROM node:24-bookworm-slim AS builder
ENV CI=true \
    NODE_OPTIONS=--max-old-space-size=8192
WORKDIR /app
RUN npm install --global pnpm@11.16.0
COPY vben/ ./
RUN pnpm install --frozen-lockfile --registry=https://registry.npmjs.org
RUN pnpm run build:antd

FROM nginx:stable-alpine AS production
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/apps/web-antd/dist /usr/share/nginx/html
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
