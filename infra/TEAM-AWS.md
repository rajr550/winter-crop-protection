# Continue the existing AWS account

> Historical handoff only. The Mumbai branch uses [MUMBAI.md](MUMBAI.md).
> Do not run these older provisioning commands for the Mumbai pilot.

**Do not start another stack.** The application can run entirely locally using [TEAM-START.md](../TEAM-START.md). Use one shared AWS account, individual logins and one operator at a time for live queues. No public website, public function URL, API keys in files, AWS plan upgrade or unapproved spend. The target is USD 10–20 per month, not a guaranteed cap.

## One-time owner setup

1. In the original AWS account, use an authorized IAM administrator. In IAM > Users > Create user create **FarmSaathi-Atharva** and **FarmSaathi-Shiv** individually, without a custom path. Enable management console access, choose IAM user, use unique generated passwords and require change on first use. Give each person only their own sign-in instructions privately. Enable individual MFA under Security credentials. If they cannot enroll, arrange administrator-assisted enrollment. Never share root credentials, personal profiles, permanent keys or MFA seeds.
2. Create a group named FarmSaathiTeam. Attach AWS managed SignInLocalDevelopmentAccess for CLI browser login and ensure users can change their own passwords. Add the two users. If IAM Identity Center already manages workforce access, prefer its individual assignments and role trust instead of duplicating identities.
3. Get the account number from the AWS account menu and the pilot identifier from the existing Mumbai SQS queue named crop-trial-PILOT_ID-events.fifo. Check that the matching review.fifo exists. The identifier is the 32 lowercase hex characters between crop-trial- and -events.fifo. No queue recreation. Supply these two values privately to each teammate or share the generated FarmSaathi-team.json outside Git.
4. Use the bootstrap below. In IAM add the rendered **TeamQueueAccess.json** as a group inline policy. It permits synthetic messaging on just the two queues. It cannot create or delete queues.
5. To allow both to deploy, open IAM > Roles > FarmSaathiDeploymentRole > Trust relationships > Edit trust policy. Append the single object in the rendered **TrustAddition.json** to the existing Statement array, preserving current access. Save only after both users exist. This trusts the two named same-account identities with MFA. Verify the actual attached policies and boundary first. **FarmSaathiDeploy and FarmSaathiNetwork include powerful network, service and deletion privileges.** Reserve this role for trusted operators and use only when deploying. Do not attach those policies directly to the users. Sign in with MFA before switching roles. A session missing the MFA claim will be denied. Use the console switch role with MFA or have the administrator review the session method rather than removing MFA.
6. The owner remains responsible for billing. Review IAM users, active resources, billing, credit expiration and alerts together before the owner steps away. No AWS access or billing ownership transfers with GitHub.

## Bootstrap on any Windows laptop

Run the local launcher first with -SetupOnly. From the repo root:

~~~powershell
$account = Read-Host 'AWS account number'
$pilot = Read-Host '32-character pilot identifier from the existing Mumbai queue'
if ($account -notmatch '^\d{12}$' -or $pilot -notmatch '^[0-9a-f]{32}$') { throw 'Check identifiers' }
@{account=$account;pilot=$pilot} | ConvertTo-Json | Set-Content "$HOME\FarmSaathi-team.json" -Encoding ascii
.\.venv-pwa\Scripts\python.exe infra/render_team.py
~~~

If the owner gave you the JSON, place it in your home folder and run just the last line. The renderer writes account-specific copies of the checked-in [templates](iam-templates/) under your home folder. These are configuration templates from the last project setup, not a live IAM export. Keep them private. Environment names are in [team.env.example](team.env.example).

## Use existing queues

Use a recent AWS CLI v2 with [browser login](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html). Use your own identity. Test only fictional data. The setup below does not provision infrastructure.

~~~powershell
uv pip install --python .venv-pwa/Scripts/python.exe "botocore[crt]==1.45.5"
aws login --profile farm-team --region ap-south-1
aws sts get-caller-identity --profile farm-team
.\.venv-pwa\Scripts\python.exe -X utf8 frontend/local.py --team-sqs
~~~

Open http://127.0.0.1:4175. This uses the original encrypted FIFO pair, local routing and a temporary local DB. Messages expire after 600 seconds. One active process only, otherwise the two independent demo databases could consume each other's messages. The app stops after 30 minutes. If messages remain, inspect before retrying. Avoid --aws-hybrid for team access because it uses the original owner's profile and can create disposable queues.

## Resource map and continuity

The following was recorded during previous deployments. Verify with the console before changing resources.

- ap-south-1 SQS names crop-trial-PILOT_ID-events.fifo and crop-trial-PILOT_ID-review.fifo. Each URL is https://sqs.ap-south-1.amazonaws.com/ACCOUNT_ID/QUEUE_NAME.
- us-east-1 CloudFormation farmsaathi-serverless reached CREATE_COMPLETE. Outputs State and ApiRole identify private bucket farmsaathi-state-ACCOUNT_ID and execution role arn:aws:iam::ACCOUNT_ID:role/farmsaathi-api. These exist independently of the proposed Lambda function.
- us-east-1 farmsaathi-pilot rolled back after CloudFront verification failed. The separate temporary Fargate test exited 0. Its temporary stack, farmsaathi-evidence and test ECR repositories/storage were removed. Do not run the old full stack release or recreate deleted tests.
- The account was on the free plan. An earlier screenshot showed USD 100 remaining and June 18, 2027 as the free access end date or earlier credit depletion. This is historical. Current bill, credits, credit expirations and complete active resources require owner verification under Billing > Bills, Credits and Free Tier. No current zero-bill claim.
- us-east-1 Lambda farmsaathi-api creation failed. No running private hosted PWA, database service or permanent ECS deployment was verified. The serverless pilot is separate from the complete local flow. Its browser cookie separates sample sessions but does not authenticate team members. Session expiry is not S3 object deletion.

## Deployment operator

~~~powershell
$account = (Get-Content "$HOME\FarmSaathi-team.json" -Raw | ConvertFrom-Json).account
aws configure set role_arn "arn:aws:iam::${account}:role/FarmSaathiDeploymentRole" --profile farm-deploy
aws configure set source_profile farm-team --profile farm-deploy
aws configure set region us-east-1 --profile farm-deploy
aws sts get-caller-identity --profile farm-deploy
aws cloudformation describe-stacks --stack-name farmsaathi-serverless --profile farm-deploy --query 'Stacks[0].Outputs'
uv pip install --target .localdeps/pilot-runtime --python-platform x86_64-manylinux2014 --python-version 3.12 --only-binary :all: pydantic==2.13.5
.\.venv-pwa\Scripts\python.exe infra/package_pilot.py
.\.venv-pwa\Scripts\python.exe -m pytest tests/test_pilot_cloud.py tests/test_team_access.py tests/test_farm_chat.py -q
~~~

**Known blockers** (identifiers omitted). Lambda reported AccessDeniedException on lambda:CreateFunction because "no identity-based policy allows the lambda:CreateFunction action". Bedrock for amazon.nova-micro-v1:0 returned NOT_AUTHORIZED and ValidationException "Operation not allowed". CloudFront returned "Your account must be verified before you can add new CloudFront resources." Contact AWS Support for that account issue. No plan upgrade. Full original error logs are not included.

Review FarmSaathiServerless.json as the historical proposal. For team-only deployment remove all FunctionUrlConfig actions, AddPermission and RemovePermission before granting. Use the reduced FarmSaathiPrivateLambda.json for the deployment role only. Compare FarmSaathiTaskBoundaryV2.json with the current FarmSaathiTaskBoundary policy and merge the session allowance into the existing boundary as a new default version. Do not overwrite unrelated statements or create a differently named boundary. The current trust template is historical. Preserve the live trust policy.

After approval and only if the stack exists and the function is absent, deploy a private function only. Stop if GetFunction returns anything other than ResourceNotFoundException for the initial creation. If the function already exists, review deployed code and environment before any update.

~~~powershell
aws lambda get-function --function-name farmsaathi-api --profile farm-deploy --query 'Configuration.State'
$bucket = aws cloudformation describe-stacks --stack-name farmsaathi-serverless --profile farm-deploy --query "Stacks[0].Outputs[?OutputKey=='State'].OutputValue" --output text
if ($LASTEXITCODE -or $bucket -ne "farmsaathi-state-$account") {throw 'Unexpected state bucket'}
aws lambda create-function --function-name farmsaathi-api --runtime python3.12 --role "arn:aws:iam::${account}:role/farmsaathi-api" --handler frontend.pilot_api.handler --timeout 8 --memory-size 256 --environment "Variables={BUCKET=$bucket}" --zip-file fileb://.localdeps/farm-api.zip --profile farm-deploy
aws lambda wait function-active-v2 --function-name farmsaathi-api --profile farm-deploy
aws logout --profile farm-team
~~~

The Lambda creation command alone gives no browser access. Next implement a private authenticated transport restricted to the three approved identities and test isolation before serving the hosted PWA. No anonymous endpoints. No public assets or shared AWS credentials. Existing CloudFront and web templates are historical and unsuitable for this privacy requirement.
