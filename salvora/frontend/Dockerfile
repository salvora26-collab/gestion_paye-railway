FROM node:22-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY docker-entrypoint.d/10-require-backend-url.envsh /docker-entrypoint.d/10-require-backend-url.envsh
RUN sed -i 's/\r$//' /docker-entrypoint.d/10-require-backend-url.envsh && \
    chmod +x /docker-entrypoint.d/10-require-backend-url.envsh

ENV PORT=8080 \
    NGINX_ENVSUBST_FILTER=^(PORT|BACKEND_URL|NGINX_RESOLVER)$

EXPOSE 8080
