# Deploy the agent on AWS

**For offline development stop here and use [the local check](../README.md#test-the-aws-integration-offline).** The following steps can incur costs, including image storage before the stack is created. WorkerCount defaults to zero. The template rejects a new deployment with the default BillingAcknowledgement value. This gate cannot cap charges after approval.

The stack creates an ECS cluster, worker task definition and service, worker security group, IAM roles, logs and a backlog alarm. It uses existing private networking, ECR, a Secrets Manager secret and Member 1's PostgreSQL database. The worker has no permission to send SQS messages.

See the [advisor deployment guide](ADVISOR.md) for the separate Member 3 service,
its private HTTPS origin and the worker's AdvisorUrl setting.

## Prepare

- Choose QUEUE_OWNERSHIP before first deployment. With `create`, the stack owns crop-agent-v1.fifo, its FIFO dead-letter queue, TLS policy and dead-letter alarm. With `existing`, Member 1 manages all four in the same account and region. Changing from create to existing on an active stack can delete the managed queues. Plan a migration first.
- The worker checks for encryption, visibility of at least 120 seconds and a separate FIFO dead-letter queue after five receives. Use SQS-managed encryption with the supplied roles. Customer-managed KMS keys require additional scoped permissions.
- Use a VPC with private subnets and access to STS, ECR, S3 image layers, CloudWatch Logs, Secrets Manager, SQS and Bedrock Runtime through endpoints or configured egress. Ensure both HTTPS services are reachable. Allow database access only from the worker security group and the other approved clients.
- Use an existing private ECR repository in the same account and region. Choose an enabled, regional, direct-invocation Bedrock model that supports Converse tool calls. The supplied role grants only that regional foundation model. Cross-region inference profiles require different IAM resources.
- Store a JSON object in Secrets Manager containing DATABASE_URL and CENTRAL_SIGNING_KEY, plus ADVISOR_SIGNING_KEY when Member 3 is connected. Use separate signing keys and an encrypted PostgreSQL connection. For certificate verification, include the appropriate CA bundle in your image and configure sslmode=verify-full and sslrootcert. The template assumes the default Secrets Manager encryption key. An external customer-managed key needs an additional scoped decrypt grant.
- Configure an AWS CLI profile and Docker. These commands assume the current directory is the project root and that the following variables have been set to actual values.

Only after approving potential charges, set CROP_BILLING_ACK to `I_ACCEPT_AWS_CHARGES` for the deployment session. Set CROP_AWS_ACCOUNT_ID to the expected account and use a scoped deployment role.

~~~powershell
if ($env:CROP_BILLING_ACK -cne 'I_ACCEPT_AWS_CHARGES') { throw 'Deployment disabled' }
if ($env:QUEUE_OWNERSHIP -cnotin @('create', 'existing')) { throw 'Choose a queue owner first' }
$region = $env:AWS_DEFAULT_REGION
$account = aws sts get-caller-identity --query Account --output text
if ($LASTEXITCODE -ne 0 -or !$account -or $account -ne $env:CROP_AWS_ACCOUNT_ID) { throw 'Check AWS account' }
$registry = "$account.dkr.ecr.$region.amazonaws.com"
$image = "$registry/$($env:ECR_REPOSITORY):$($env:BUILD_TAG)"
aws ecr get-login-password --region $region | docker login --username AWS --password-stdin $registry
docker build --platform linux/amd64 -t $image .
docker push $image
$parameters = @(
  "BillingAcknowledgement=$env:CROP_BILLING_ACK", "QueueOwnership=$env:QUEUE_OWNERSHIP",
  "Image=$image", "Vpc=$env:VPC_ID", "PrivateSubnets=$env:PRIVATE_SUBNET_IDS",
  "CentralUrl=$env:CENTRAL_URL", "SecretArn=$env:SECRET_ARN",
  "ModelProvider=bedrock"
  "ModelId=$env:BEDROCK_MODEL_ID"
)
if ($env:ADVISOR_URL) { $parameters += "AdvisorUrl=$env:ADVISOR_URL" }
aws cloudformation deploy --region $region --template-file infra/worker.yaml --stack-name crop-agent --capabilities CAPABILITY_IAM --parameter-overrides $parameters WorkerCount=0
aws cloudformation describe-stacks --region $region --stack-name crop-agent --query "Stacks[0].Outputs"
~~~

PRIVATE_SUBNET_IDS is a comma-separated list. Use an immutable BUILD_TAG. The first deployment leaves workers stopped. Give the WorkerSecurityGroup access to the shared PostgreSQL service, connect the S1 producer to QueueUrl and grant its role sqs:GetQueueAttributes and sqs:SendMessage on QueueArn. Confirm S1 has applied the conversation schema. Then start the consumers.

~~~powershell
aws cloudformation deploy --region $region --template-file infra/worker.yaml --stack-name crop-agent --capabilities CAPABILITY_IAM --parameter-overrides $parameters WorkerCount=2
~~~

Open ECS service events and CloudWatch logs. Send a synthetic incident through S1 and follow [the joint checks](../HANDOFF.md). The two CloudWatch alarms indicate old messages and DLQ arrivals. Configure alarm notifications separately if desired. Inspect m2_review before replay. For a late event, reconcile with current state and have S1 generate a new event when needed. Avoid replaying old approvals.

Scale WorkerCount to zero to stop Fargate compute when done. Queues, logs, alarms, secrets, networking and the database can still incur charges. Preserve required records before retiring the stack. Never share the secret values or real farmer chat in demo logs.
