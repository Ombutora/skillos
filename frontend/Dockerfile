# Builds the web app and serves it with nginx, which also forwards /api and /scim to the API.
# One origin for browser and API: no CORS, and cookies used by single sign-on just work.
FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY --from=build /web/dist /usr/share/nginx/html
# Where the API is reachable from this container.
ENV API_UPSTREAM=http://api:8000
EXPOSE 8080
