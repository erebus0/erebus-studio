r"""Deploy the always-on Erebus Studio producer on a new EC2 instance.

Creates ONLY new Erebus Studio resources:
  - S3 config objects (studio bundle, env, DB snapshot)
  - IAM role + instance profile for the studio EC2
  - security group
  - t3.medium Ubuntu 24.04 instance
Does not modify existing instances, databases, or VPC resources.

Run: .\.venv\Scripts\python cloud\deploy_studio_ec2.py
"""
from __future__ import annotations

import base64
import json
import os
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REGION = "ap-south-1"
ROLE_NAME = "erebus-studio-ec2-role"
PROFILE_NAME = "erebus-studio-ec2-profile"
SG_NAME = "erebus-studio-worker-sg"
INSTANCE_TAG = "ErebusStudioWorker"
INSTANCE_TYPE = "t3.medium"


def _bundle(bucket: str, s3) -> None:
    certs = ROOT / ".secrets" / "aws_credentials"
    if certs.exists():
        os.environ["AWS_SHARED_CREDENTIALS_FILE"] = str(certs)
    include_dirs = ["pipeline", "config"]
    include_files = ["requirements.txt", "scripts/studio_worker.py"]
    out = ROOT / "cloud" / "studio_bundle.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for d in include_dirs:
            for p in (ROOT / d).rglob("*"):
                rel = p.relative_to(ROOT).as_posix()
                if rel == "config/voice.json":
                    continue  # preserve the live voice state on the EC2 instance
                if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                    zf.write(p, rel)
        for f in include_files:
            p = ROOT / f
            zf.write(p, p.relative_to(ROOT).as_posix())
    s3.put_object(Bucket=bucket, Key="config/studio_bundle.zip", Body=out.read_bytes(), ContentType="application/zip")
    s3.put_object(Bucket=bucket, Key="config/studio.env", Body=(ROOT / ".env").read_bytes(), ContentType="text/plain")
    # SQLite backup snapshot
    src_path = ROOT / "data" / "news.db"
    snap = ROOT / "data" / "studio_seed.db"
    src = sqlite3.connect(str(src_path))
    dst = sqlite3.connect(str(snap))
    src.backup(dst)
    dst.close(); src.close()
    s3.put_object(Bucket=bucket, Key="config/studio_seed.db", Body=snap.read_bytes(), ContentType="application/octet-stream")
    print("Uploaded studio bundle + env + DB snapshot to S3")


def _iam(iam) -> str:
    trust = json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]})
    try:
        role = iam.get_role(RoleName=ROLE_NAME)["Role"]
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "NoSuchEntity":
            raise
        role = iam.create_role(RoleName=ROLE_NAME, AssumeRolePolicyDocument=trust, Description="Erebus Studio EC2 producer role")["Role"]
    iam.attach_role_policy(RoleName=ROLE_NAME, PolicyArn="arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore")
    cfg = json.loads((ROOT / "config" / "aws.json").read_text())
    bucket = cfg["bucket"]
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": f"arn:aws:s3:::{bucket}"},
            {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], "Resource": f"arn:aws:s3:::{bucket}/*"},
            {"Effect": "Allow", "Action": ["polly:SynthesizeSpeech", "polly:DescribeVoices", "polly:GetVoice", "polly:CreateVoice", "polly:DeleteVoice"], "Resource": "*"},
        ],
    }
    iam.put_role_policy(RoleName=ROLE_NAME, PolicyName="erebus-studio-s3-access", PolicyDocument=json.dumps(policy))
    try:
        iam.get_instance_profile(InstanceProfileName=PROFILE_NAME)
    except ClientError:
        iam.create_instance_profile(InstanceProfileName=PROFILE_NAME)
    try:
        iam.add_role_to_instance_profile(InstanceProfileName=PROFILE_NAME, RoleName=ROLE_NAME)
    except ClientError:
        pass
    return role["Arn"]


def _user_data(bucket: str) -> str:
    return f"""#!/bin/bash
set -euxo pipefail
exec > >(tee /var/log/erebus-bootstrap.log | logger -t erebus-bootstrap -s 2>/dev/console) 2>&1
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3.12-venv python3-pip unzip curl ca-certificates git ffmpeg snapd
curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip -o /tmp/awscliv2.zip
unzip -q /tmp/awscliv2.zip -d /tmp
/tmp/aws/install
systemctl enable --now snapd.socket || true
snap wait system seed.loaded || true
snap install amazon-ssm-agent --classic || true
systemctl enable --now snap.amazon-ssm-agent.amazon-ssm-agent.service || true
mkdir -p /opt/erebus && cd /opt/erebus
aws s3 cp s3://{bucket}/config/studio_bundle.zip /opt/erebus/bundle.zip --region {REGION}
unzip -o bundle.zip -d /opt/erebus
aws s3 cp s3://{bucket}/config/studio.env /opt/erebus/.env --region {REGION}
chmod 600 /opt/erebus/.env
mkdir -p /opt/erebus/data /opt/erebus/logs
aws s3 cp s3://{bucket}/config/studio_seed.db /opt/erebus/data/news.db --region {REGION} || true
mkdir -p /opt/erebus/data/voice/from_channel
aws s3 cp s3://{bucket}/config/voice/ /opt/erebus/data/voice/from_channel/ --recursive --region {REGION} || true
python3 -m venv /opt/erebus/.venv
/opt/erebus/.venv/bin/pip install --upgrade pip
/opt/erebus/.venv/bin/pip install -r /opt/erebus/requirements.txt
/opt/erebus/.venv/bin/python -m playwright install --with-deps chromium
cat > /etc/systemd/system/erebus-approval.service <<'EOF'
[Unit]
Description=Erebus Studio Telegram approval listener
After=network-online.target
[Service]
Type=simple
WorkingDirectory=/opt/erebus
Environment=PYTHONUTF8=1
Environment=AWS_DEFAULT_REGION={REGION}
ExecStart=/opt/erebus/.venv/bin/python -m pipeline.cli approval listen
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/erebus-worker.service <<'EOF'
[Unit]
Description=Erebus Studio content producer
After=network-online.target
[Service]
Type=simple
WorkingDirectory=/opt/erebus
Environment=PYTHONUTF8=1
Environment=PYTHONPATH=/opt/erebus
Environment=AWS_DEFAULT_REGION={REGION}
ExecStart=/opt/erebus/.venv/bin/python /opt/erebus/scripts/studio_worker.py
Restart=always
RestartSec=15
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now erebus-approval.service erebus-worker.service
echo BOOTSTRAP_DONE > /opt/erebus/bootstrap.done
"""


def main() -> int:
    os.environ["AWS_SHARED_CREDENTIALS_FILE"] = str(ROOT / ".secrets" / "aws_credentials")
    os.environ["AWS_DEFAULT_REGION"] = REGION
    sess = boto3.Session(region_name=REGION)
    cfg = json.loads((ROOT / "config" / "aws.json").read_text())
    bucket = cfg["bucket"]
    s3 = sess.client("s3")
    _bundle(bucket, s3)
    ec2 = sess.client("ec2")
    iam = sess.client("iam")
    ssm = sess.client("ssm")
    # Reuse an existing ErebusStudioWorker if present; never touch anything else.
    existing = ec2.describe_instances(Filters=[{"Name": "tag:Name", "Values": [INSTANCE_TAG]}, {"Name": "instance-state-name", "Values": ["pending", "running", "stopped"]}])["Reservations"]
    instance_id = None
    if existing:
        inst = existing[0]["Instances"][0]
        instance_id = inst["InstanceId"]
        print("Existing ErebusStudioWorker found:", instance_id, inst["State"]["Name"])
        if inst["State"]["Name"] == "stopped":
            ec2.start_instances(InstanceIds=[instance_id])
    else:
        _iam(iam)
        vpcs = ec2.describe_vpcs(Filters=[{"Name": "is-default", "Values": ["true"]}])["Vpcs"]
        if not vpcs:
            raise RuntimeError("No default VPC found; create the instance manually")
        vpc_id = vpcs[0]["VpcId"]
        subnets = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}])["Subnets"]
        public_subnets = [s for s in subnets if s.get("MapPublicIpOnLaunch")] or subnets
        subnet = public_subnets[0]
        try:
            sg_id = ec2.create_security_group(GroupName=SG_NAME, Description="Erebus Studio worker (no inbound)", VpcId=vpc_id)["GroupId"]
        except ClientError as exc:
            if "InvalidGroup.Duplicate" not in str(exc):
                raise
            sg_id = ec2.describe_security_groups(Filters=[{"Name": "group-name", "Values": [SG_NAME]}])["SecurityGroups"][0]["GroupId"]
        try:
            ec2.authorize_security_group_egress(GroupId=sg_id, IpPermissions=[{"IpProtocol": "-1", "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}])
        except ClientError as exc:
            if "InvalidPermission.Duplicate" not in str(exc):
                raise
        ami = ssm.get_parameter(Name="/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id")["Parameter"]["Value"]
        ud = base64.b64encode(_user_data(bucket).encode()).decode()
        resp = ec2.run_instances(
            ImageId=ami, InstanceType=INSTANCE_TYPE, MinCount=1, MaxCount=1,
            IamInstanceProfile={"Name": PROFILE_NAME},
            NetworkInterfaces=[{"DeviceIndex": 0, "SubnetId": subnet["SubnetId"], "Groups": [sg_id], "AssociatePublicIpAddress": True}],
            BlockDeviceMappings=[{"DeviceName": "/dev/sda1", "Ebs": {"VolumeSize": 30, "VolumeType": "gp3", "Encrypted": True, "DeleteOnTermination": True}}],
            UserData=ud,
            TagSpecifications=[{"ResourceType": "instance", "Tags": [{"Key": "Name", "Value": INSTANCE_TAG}, {"Key": "Project", "Value": "ErebusStudio"}]}],
        )
        instance_id = resp["Instances"][0]["InstanceId"]
        print("Launched new ErebusStudioWorker:", instance_id)
    # Wait for SSM agent
    print("Waiting for SSM agent (bootstrap may take several minutes)...", flush=True)
    deadline = time.time() + 900
    while time.time() < deadline:
        info = ssm.describe_instance_information(Filters=[{"Key": "InstanceIds", "Values": [instance_id]}])["InstanceInformationList"]
        if info and info[0].get("PingStatus") == "Online":
            print("SSM online.")
            break
        time.sleep(15)
    else:
        raise RuntimeError("Instance did not register with SSM in 15 minutes")
    out = ROOT / "config" / "studio_ec2.json"
    out.write_text(json.dumps({"instance_id": instance_id, "region": REGION, "instance_type": INSTANCE_TYPE}, indent=2), encoding="utf-8")
    print("Saved", out)
    print("Next: run a remote SSM command to verify /opt/erebus/bootstrap.done and service status.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
