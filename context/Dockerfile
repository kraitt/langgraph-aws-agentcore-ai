# The context layer on AWS Lambda. `cdk deploy` builds this for ARM64 from the folder
# cdk/stacks/packages.py makes, not from the root of the repo.
FROM public.ecr.aws/lambda/python:3.12

# The packages change less often than the code, so they have a layer of their own.
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary :all: --target . -r requirements.txt

COPY context context

CMD ["context.server.handler"]
