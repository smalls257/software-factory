FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS builder
WORKDIR /app

COPY package.json package-lock.json* ./
# Strictly the lockfile: falling back to a plain install would ignore it exactly when it is the problem.
RUN npm ci

COPY tsconfig.json vite.config.ts index.html ./
COPY src ./src
# `npm run build` type-checks the unit tests too, and one of them tests an e2e helper.
COPY e2e ./e2e
RUN npm run build

FROM nginx:alpine@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8
COPY --from=builder /app/dist /usr/share/nginx/html
# The user guide lives in docs/user-guide (outside this build context); compose passes that folder
# in as the `user-guide` build context so the app can link to it without a second copy in the repo.
COPY --from=user-guide user-guide.html /usr/share/nginx/html/user-guide.html
COPY nginx.conf.template /etc/nginx/templates/default.conf.template

EXPOSE 3000

# Extra hostnames arrive semicolon-separated (the .NET AllowedHosts format) and nginx wants spaces.
CMD ["/bin/sh", "-c", "export FACTORY_EXTRA_NGINX_HOSTS=$(echo \"$FACTORY_EXTRA_ALLOWED_HOSTS\" | tr ';' ' ') && envsubst '${FACTORY_EXTRA_NGINX_HOSTS}' < /etc/nginx/templates/default.conf.template > /etc/nginx/conf.d/default.conf && exec nginx -g 'daemon off;'"]
