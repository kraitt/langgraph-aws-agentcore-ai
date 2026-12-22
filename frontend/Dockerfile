# The frontend on AWS Lambda. `cdk deploy` builds this for ARM64 from the folder
# cdk/stacks/packages.py makes, not from the root of the repo.

# First the page, with the Node of .nvmrc.
FROM public.ecr.aws/docker/library/node:26-slim AS page

WORKDIR /page

# The packages change less often than the code, so they have a layer of their own. Their
# scripts are for a laptop: they add git hooks and a browser for the tests.
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund

# page.py puts an install's own sign-in in place of the two names. With no address for
# the API, the page calls the one it's served from.
ENV COGNITO_USER_POOL_ID=__USER_POOL_ID__ \
    COGNITO_CLIENT_ID=__CLIENT_ID__ \
    COGNITO_ENDPOINT="" \
    VITE_UNDERCOVER_API=""
COPY tsconfig.json ./
COPY frontend frontend
RUN npx vite build frontend --mode aws --logLevel warn

# Then the function, which needs no packages: only the page and what serves it.
FROM public.ecr.aws/lambda/python:3.12

COPY page.py .
COPY frontend/server.py frontend/
COPY --from=page /page/frontend/dist frontend/dist

CMD ["page.handler"]
