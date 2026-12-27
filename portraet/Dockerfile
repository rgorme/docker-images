FROM node:26-alpine AS build

WORKDIR /src
ENV ASTRO_TELEMETRY_DISABLED=1
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
COPY . .
RUN npm run build

# The digest lets Renovate see rebuilds of the tag, which bring security fixes.
FROM nginxinc/nginx-unprivileged:1.30-alpine-slim@sha256:5d8bb9437d74a600ec5dbf90c035451c724dc33eac8d3a71078f6f8612c345f6
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /srv/portraet
EXPOSE 8080
