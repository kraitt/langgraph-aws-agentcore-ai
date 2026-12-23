# IAM permissions for the CDK deployment

What an AWS identity needs to deploy the `UnderCover` stack in [`cdk/`](cdk/README.md).

This comes from the CDK code, the synthesized template, the current CDK bootstrap template and AWS's CloudFormation resource schemas. It has not been tested against an AWS account.

## Summary

| Step | Who | Needs |
|---|---|---|
| `cdk bootstrap`, once per account and region | An admin | `AdministratorAccess`, or the rights in [section 1](#1-cdk-bootstrap) |
| `cdk deploy`, `diff`, `destroy` | The deployer | `sts:AssumeRole` on four `cdk-*` roles |
| Creating the resources | CloudFormation, with the `cfn-exec` role | `AdministratorAccess` by default, or a [narrower policy](#narrower-policy-untested) |

In the policies below, replace `ACCOUNT_ID` and `REGION`.

## 1. `cdk bootstrap`

This creates IAM roles, an S3 bucket, an ECR repository and an SSM parameter. The identity running it needs create and manage rights on:

- **CloudFormation:** the `CDKToolkit` stack
- **IAM:** `cdk-hnb659fds-*` roles and their policies
- **S3, ECR and SSM:** the `cdk-hnb659fds-*` bucket and repository, and `/cdk-bootstrap/*`

It is needed once for each account and region, not only once per account.

## 2. `cdk deploy`, `diff` and `destroy`

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "sts:AssumeRole",
      "Resource": [
        "arn:aws:iam::ACCOUNT_ID:role/cdk-hnb659fds-deploy-role-ACCOUNT_ID-REGION",
        "arn:aws:iam::ACCOUNT_ID:role/cdk-hnb659fds-file-publishing-role-ACCOUNT_ID-REGION",
        "arn:aws:iam::ACCOUNT_ID:role/cdk-hnb659fds-image-publishing-role-ACCOUNT_ID-REGION",
        "arn:aws:iam::ACCOUNT_ID:role/cdk-hnb659fds-lookup-role-ACCOUNT_ID-REGION"
      ]
    }
  ]
}
```

The deployer may also need:

- **To use `aws login`, as the README does:** the AWS managed policy `SignInLocalDevelopmentAccess`.
- **To run the `PasswordCommand` output:** `secretsmanager:GetSecretValue` on that secret.

> **Warning:** CloudFormation creates the resources with `cdk-hnb659fds-cfn-exec-role`, which has `AdministratorAccess` by default. Anyone with the small policy above can therefore effectively act as an admin, by deploying a template of their choice.

## 3. The CloudFormation execution role

The default admin policy covers everything. These are the services the stack uses:

| Service | Used for |
|---|---|
| IAM | 16 roles, their policies, `PassRole` and service-linked roles |
| Lambda | 11 functions, their URLs, and invoking custom resources |
| Bedrock AgentCore | 2 runtimes, 2 memories, gateway and targets, policy engine and policies, OAuth provider |
| Bedrock | Guardrail, prompts and their versions |
| DynamoDB | 27 tables |
| Cognito | User pool, domain, clients, resource server |
| API Gateway, CloudWatch Logs, Secrets Manager | HTTP API, log groups, handler password and OAuth secret |
| ECR, S3, SSM | Reading images, code and the bootstrap version |

### Narrower policy (untested)

A starting point where `AdministratorAccess` isn't allowed:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "StackServices",
      "Effect": "Allow",
      "Action": [
        "apigateway:*",
        "bedrock:*",
        "bedrock-agentcore:*",
        "cognito-idp:*",
        "dynamodb:*",
        "lambda:*",
        "logs:*",
        "secretsmanager:*",
        "iam:PassWorkloadIdentityTemplate"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ReadAssets",
      "Effect": "Allow",
      "Action": [
        "ecr:BatchGetImage",
        "ecr:GetDownloadUrlForLayer",
        "s3:GetObject",
        "s3:GetObjectVersion",
        "ssm:GetParameter",
        "ssm:GetParameters"
      ],
      "Resource": [
        "arn:aws:ecr:REGION:ACCOUNT_ID:repository/cdk-hnb659fds-*",
        "arn:aws:s3:::cdk-hnb659fds-assets-*/*",
        "arn:aws:ssm:REGION:ACCOUNT_ID:parameter/cdk-bootstrap/*"
      ]
    },
    {
      "Sid": "StackRoles",
      "Effect": "Allow",
      "Action": [
        "iam:CreateRole",
        "iam:DeleteRole",
        "iam:GetRole",
        "iam:UpdateRole",
        "iam:UpdateRoleDescription",
        "iam:UpdateAssumeRolePolicy",
        "iam:TagRole",
        "iam:UntagRole",
        "iam:ListRoleTags",
        "iam:PutRolePolicy",
        "iam:GetRolePolicy",
        "iam:DeleteRolePolicy",
        "iam:ListRolePolicies",
        "iam:AttachRolePolicy",
        "iam:DetachRolePolicy",
        "iam:ListAttachedRolePolicies"
      ],
      "Resource": "arn:aws:iam::ACCOUNT_ID:role/UnderCover-*"
    },
    {
      "Sid": "PassStackRoles",
      "Effect": "Allow",
      "Action": "iam:PassRole",
      "Resource": "arn:aws:iam::ACCOUNT_ID:role/UnderCover-*",
      "Condition": {
        "StringEquals": {
          "iam:PassedToService": [
            "lambda.amazonaws.com",
            "bedrock-agentcore.amazonaws.com"
          ]
        }
      }
    },
    {
      "Sid": "AgentCoreServiceLinkedRoles",
      "Effect": "Allow",
      "Action": "iam:CreateServiceLinkedRole",
      "Resource": "arn:aws:iam::ACCOUNT_ID:role/aws-service-role/*",
      "Condition": {
        "StringLike": {
          "iam:AWSServiceName": "*bedrock-agentcore.amazonaws.com"
        }
      }
    }
  ]
}
```

An admin saves it as a managed policy and applies it with:

```sh
npx aws-cdk bootstrap --cloudformation-execution-policies arn:aws:iam::ACCOUNT_ID:policy/POLICY_NAME
```

This still allows privilege escalation, because it can create roles and give them any permissions. Closing that gap needs a permissions boundary.

If you narrow it further, keep these easily missed permissions:

- **`bedrock-agentcore:InvokeGateway`:** without it, creating the Cedar policies fails. AWS documents this, but the CloudFormation schema omits it.
- **`bedrock-agentcore:ManageResourceScopedPolicy` and `bedrock-agentcore:ManageAdminPolicy`:** the Cedar policies need these too.
- **`lambda:InvokeFunction`:** CloudFormation uses it to run the custom resources.

## Other things that can block a deploy

- **Organization limits:** service control policies or permissions boundaries can override all of the above, even for admins. Common ones block public Lambda URLs (`api-finish` has one), IAM role creation or certain regions.
- **Region:** it must support Bedrock AgentCore.
- **Local tools:** Docker must be running and able to build `linux/arm64` images.
- **Model access:** this isn't needed to deploy, but the agents need access to their Bedrock models once they run.

## Sources

- [AgentCore Gateway and Policy permissions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-permissions.html)
- [AgentCore service-linked roles](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/service-linked-roles.html)
- [CDK bootstrap template](https://github.com/aws/aws-cdk-cli/blob/main/packages/aws-cdk/lib/api/bootstrap/bootstrap-template.yaml)
- [CloudFormation resource schemas](https://schema.cloudformation.us-east-1.amazonaws.com/CloudformationSchema.zip)
