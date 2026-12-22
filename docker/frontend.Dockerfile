# The dashboard, built and served by nginx, which passes /api on to the backend. Built
# from the root of the repo.
FROM node:26-slim AS page

WORKDIR /page
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund

ARG COGNITO_USER_POOL_ID COGNITO_CLIENT_ID COGNITO_ENDPOINT
COPY tsconfig.json ./
COPY frontend frontend
# A mode of its own, in which vite.config.ts reads no .env.
RUN COGNITO_USER_POOL_ID=$COGNITO_USER_POOL_ID COGNITO_CLIENT_ID=$COGNITO_CLIENT_ID \
    COGNITO_ENDPOINT=$COGNITO_ENDPOINT npx vite build frontend --mode docker

FROM nginx:1.29-alpine
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=page /page/frontend/dist /usr/share/nginx/html
