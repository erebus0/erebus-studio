r"""Deploy the hybrid AWS Instagram publisher (S3 + Lambda + EventBridge).

Run: .\.venv\Scripts\python cloud\deploy_aws.py [--lambda-dry-run]

Only creates/updates the Erebus Studio resources named below; never touches
existing EC2 instances, databases, or unrelated resources.
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import zipfile
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.config import load_env, load_sources_config  # noqa: E402
from pipeline.publish import load_setup, load_token  # noqa: E402

REGION = "ap-south-1"
ROLE_NAME = "erebus-studio-lambda-role"
FUNCTION_NAME = "erebus-studio-publish-due"
RULE_NAME = "erebus-studio-publish-every-5-min"


def main() -> int:
    lambda_dry_run = "--lambda-dry-run" in sys.argv
    os.environ["AWS_SHARED_CREDENTIALS_FILE"] = str(ROOT / ".secrets" / "aws_credentials")
    os.environ["AWS_DEFAULT_REGION"] = REGION
    load_env(override=True)

    session = boto3.Session(region_name=REGION)
    account = session.client("sts").get_caller_identity()["Account"]
    bucket = f"erebus-studio-publisher-{account}"
    s3 = session.client("s3")
    iam = session.client("iam")
    aws_lambda = session.client("lambda")
    events = session.client("events")

    # 1) S3 bucket (private; Meta gets short-lived presigned URLs at publish time).
    try:
        s3.head_bucket(Bucket=bucket)
        print("S3 bucket exists:", bucket)
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in {"404", "NoSuchBucket", "NotFound"}:
            kwargs = {"Bucket": bucket}
            if REGION != "us-east-1":
                kwargs["CreateBucketConfiguration"] = {"LocationConstraint": REGION}
            s3.create_bucket(**kwargs)
            print("S3 bucket created:", bucket)
        else:
            raise
    s3.put_public_access_block(
        Bucket=bucket,
        PublicAccessBlockConfiguration={"BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True},
    )
    s3.put_bucket_encryption(
        Bucket=bucket,
        ServerSideEncryptionConfiguration={"Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]},
    )
    try:
        s3.put_bucket_lifecycle_configuration(
            Bucket=bucket,
            LifecycleConfiguration={
                "Rules": [
                    {"ID": "expire-post-media", "Filter": {"Prefix": "posts/"}, "Status": "Enabled", "Expiration": {"Days": 30}},
                    {"ID": "expire-old-queue", "Filter": {"Prefix": "queue/"}, "Status": "Enabled", "Expiration": {"Days": 365}},
                ]
            },
        )
    except ClientError as exc:
        print("Lifecycle warning:", exc.response.get("Error", {}).get("Message", str(exc))[:160])

    # 2) IAM role for Lambda.
    trust = {
        "Version": "2012-10-17",
        "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}],
    }
    try:
        role = iam.get_role(RoleName=ROLE_NAME)["Role"]
        print("IAM role exists:", ROLE_NAME)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "NoSuchEntity":
            raise
        role = iam.create_role(RoleName=ROLE_NAME, AssumeRolePolicyDocument=json.dumps(trust), Description="Erebus Studio publisher Lambda role")["Role"]
        print("IAM role created:", ROLE_NAME)
    iam.attach_role_policy(RoleName=ROLE_NAME, PolicyArn="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole")
    inline_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": f"arn:aws:s3:::{bucket}"},
            {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"], "Resource": f"arn:aws:s3:::{bucket}/*"},
        ],
    }
    iam.put_role_policy(RoleName=ROLE_NAME, PolicyName="erebus-studio-s3-queue-access", PolicyDocument=json.dumps(inline_policy))
    role_arn = role["Arn"]
    time.sleep(6)

    # 3) Lambda package + function.
    setup = load_setup()
    env_vars = {
        "BUCKET_NAME": bucket,
        "IG_USER_ID": str(setup["instagram"]["account_id"]),
        "IG_ACCESS_TOKEN": load_token(),
        "TELEGRAM_BOT_TOKEN": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        "TELEGRAM_CHAT_ID": os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", ""),
        "DRY_RUN": "1" if lambda_dry_run else "0",
        "GRAPH_VERSION": "v27.0",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(ROOT / "cloud" / "lambda_function.py", "lambda_function.py")
    zip_bytes = buffer.getvalue()
    (ROOT / "cloud" / "lambda.zip").write_bytes(zip_bytes)

    try:
        existing = aws_lambda.get_function(FunctionName=FUNCTION_NAME)
        print("Lambda exists; updating code + config:", FUNCTION_NAME)
        aws_lambda.update_function_code(FunctionName=FUNCTION_NAME, ZipFile=zip_bytes, Publish=True)
        aws_lambda.get_waiter("function_updated_v2").wait(FunctionName=FUNCTION_NAME)
        aws_lambda.update_function_configuration(
            FunctionName=FUNCTION_NAME, Runtime="python3.12", Handler="lambda_function.handler", Role=role_arn,
            Timeout=300, MemorySize=256, Environment={"Variables": env_vars},
        )
        aws_lambda.get_waiter("function_updated_v2").wait(FunctionName=FUNCTION_NAME)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
            raise
        print("Creating Lambda:", FUNCTION_NAME)
        aws_lambda.create_function(
            FunctionName=FUNCTION_NAME, Runtime="python3.12", Role=role_arn, Handler="lambda_function.handler",
            Code={"ZipFile": zip_bytes}, Description="Erebus Studio scheduled Instagram publisher",
            Timeout=300, MemorySize=256, Publish=True, Environment={"Variables": env_vars},
        )
        aws_lambda.get_waiter("function_active_v2").wait(FunctionName=FUNCTION_NAME)
    fn = aws_lambda.get_function(FunctionName=FUNCTION_NAME)
    function_arn = fn["Configuration"]["FunctionArn"]
    print("Lambda ready:", function_arn)

    # 4) EventBridge rule every 5 minutes.
    rule = events.put_rule(
        Name=RULE_NAME, ScheduleExpression="rate(5 minutes)", State="ENABLED",
        Description="Run Erebus Studio cloud publisher every 5 minutes",
    )
    rule_arn = rule["RuleArn"]
    try:
        aws_lambda.remove_permission(FunctionName=FUNCTION_NAME, StatementId="erebus-events-invoke")
    except ClientError:
        pass
    aws_lambda.add_permission(
        FunctionName=FUNCTION_NAME, StatementId="erebus-events-invoke", Action="lambda:InvokeFunction",
        Principal="events.amazonaws.com", SourceArn=rule_arn,
    )
    events.put_targets(Rule=RULE_NAME, Targets=[{"Id": "erebus-lambda-target", "Arn": function_arn}])
    print("EventBridge rule enabled:", RULE_NAME, "(rate 5 minutes)")

    config = {
        "region": REGION,
        "account_id": account,
        "bucket": bucket,
        "lambda_function": FUNCTION_NAME,
        "lambda_arn": function_arn,
        "role_name": ROLE_NAME,
        "rule_name": RULE_NAME,
        "rule_arn": rule_arn,
        "lambda_dry_run": lambda_dry_run,
        "queue_prefix": "queue/",
        "media_prefix": "posts/",
    }
    (ROOT / "config" / "aws.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    print("Wrote config/aws.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
