FROM node:20-alpine@sha256:fb4cd12c85ee03686f6af5362a0b0d56d50c58a04632e6c0fb8363f609372293 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.31-alpine@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8
# apk upgrade: trae los parches de curl, expat, c-ares, etc. de la base (R10).
RUN apk upgrade --no-cache && apk add --no-cache openssl
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY tls-init.sh /docker-entrypoint.d/00-tls-init.sh
RUN chmod +x /docker-entrypoint.d/00-tls-init.sh
EXPOSE 80 443
