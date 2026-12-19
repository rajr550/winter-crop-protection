# Bedrock and SQS with the local farm

## Reusable Mumbai pilot

Use only synthetic data and a single process per pilot. In PowerShell from the
repository root, use the existing local pilot identifier:

~~~powershell
$env:CROP_PILOT_ID = (Get-Content .localdeps/pilot-id.txt -Raw -ErrorAction Stop).Trim()
.\.venv-pwa\Scripts\python.exe -X utf8 frontend/local.py --aws-hybrid
~~~

Open http://127.0.0.1:4175. The pilot ID selects two encrypted FIFO queues in
ap-south-1. A new UUID creates a new pair. Existing queues must be empty to
reconnect. Do not run concurrent demos against one pair. Queue messages expire
after 10 minutes. The queues stay in AWS after a successful session, while
the local farm database resets. To retire the pilot, stop the app, verify
both queues are drained and delete only the matching crop-trial-UUID-events.fifo
and crop-trial-UUID-review.fifo in SQS. Use the UUID without hyphens.
Remove the CROP_PILOT_ID environment variable to return to temporary mode.

## Temporary mode

For a fully offline chat session use `python frontend/local.py --preview` in the
PWA environment. The local router verifies the Qwen 2.5 1.5B files if installed.
It classifies messages and the app formats answers from the farm snapshot.
Try “How much water do I have left?”, “and workers?”, “What should I do first
on the farm?” and “why?”. Resource changes still need confirmation.

In hybrid mode the local router also handles a failed Bedrock call or a
reached call limit. Hybrid mode still requires AWS access to start SQS.
The local model does not supply agricultural evidence or live weather.

Use fictional inputs only. This pilot has two live AWS services plus STS for identity verification. The local browser, API, PostgreSQL, advisor, weather, and notification simulation stay on the laptop.

1. Follow the environment setup in README.md. Install the login provider in that environment using `uv pip install --python .venv-pwa/Scripts/python.exe "botocore[crt]"`. Use AWS CLI v2 with browser login support.
2. In a private copy of infra/hybrid-trial-policy.json replace ACCOUNT_ID with your AWS account number before applying it. Keep that copy outside Git. Use a separate IAM profile. Choose the IAM user winter-crop-agent and complete MFA on AWS. Do not put AWS keys in browser code, chat or version control.
3. Run from the repository root in PowerShell.

~~~powershell
$aws = "$HOME\AppData\Local\WinterCrop\aws-tools\cli\Amazon\AWSCLIV2\aws.exe"
& $aws configure set region ap-south-1 --profile crop-hybrid
& $aws login --profile crop-hybrid --region ap-south-1
.\.venv-pwa\Scripts\python.exe -X utf8 frontend/local.py --aws-hybrid --models
~~~

Alternatively, use the private file at `%LOCALAPPDATA%\WinterCrop\private\trial.env` with CROP_AWS_ACCOUNT_ID, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and optional AWS_SESSION_TOKEN. Use one unquoted NAME=value per line. Keep it outside the project. Run `.\.venv-pwa\Scripts\python.exe -X utf8 frontend/local.py --aws-hybrid --models --private-env` instead of the browser login commands. This checks the account and IAM user before creating queues. Remove the key after testing.

Wait for http://127.0.0.1:4175/ and use that address. Ports 4173 and 4174 remain offline modes. The optional --models flag enables local advisor selection with the verified MiniLM and Qwen files. Without it, the advisor uses the test selector.

- Mumbai SQS receives synthetic event envelopes using two unique crop-trial FIFO queues. The worker verifies the stored receipt. The secondary queue is for failed events. Both use SQS managed encryption and 10 minute retention.
- The command parser handles exact shortcuts locally. Other messages of up to 300 characters can go to Nova Micro in us-east-1. A request includes only the current farmer text, language and routing instructions, with empty history. Try "How cold is it on the farm right now?" Check for a request ID and token usage in the terminal. Ten attempts per process, one call per eligible message, maximum 256 output tokens. Calls and queue traffic can incur charges.
- Stop with Ctrl+C and wait for verified removal of both queues. Automatic shutdown starts after 30 minutes of serving. A forced stop, lost credentials or a network failure can prevent cleanup. Check only the two exact names printed on startup in SQS before removing any leftovers. Sign out using the dedicated profile after the app stops.
- This is a disposable local exercise. Starting a new process resets farm state. No hosted infrastructure, IAM edits or account upgrade are involved.
