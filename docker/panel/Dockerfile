FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS build

WORKDIR /app

COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts

COPY web/index.html web/tsconfig.json web/vite.config.ts ./
COPY web/src ./src

ARG VITE_DATA_SOURCE=api
ENV VITE_DATA_SOURCE=${VITE_DATA_SOURCE}

RUN npm run build

FROM nginxinc/nginx-unprivileged:stable-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03

COPY docker/panel/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
