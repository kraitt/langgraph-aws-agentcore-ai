Below lists the permissions an account would need to deploy the AWS CDK stack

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