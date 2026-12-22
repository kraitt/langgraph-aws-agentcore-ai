# The API on AWS Lambda, the seed of its records and the handlers' accounts. `cdk deploy`
# builds this for ARM64 from the folder cdk/stacks/packages.py makes, not from
# the root of the repo.
FROM public.ecr.aws/lambda/python:3.12

# The packages change less often than the code, so they have a layer of their own. Beside
# the code, they come before the older boto3 that the base image has.
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary :all: --target . -r requirements.txt

COPY context context
COPY data data
COPY cognito cognito
COPY accounts.py seed.py ./
COPY api api

# The seed's function runs seed.handler in its place, and the accounts' accounts.handler.
CMD ["api.main.handler"]
