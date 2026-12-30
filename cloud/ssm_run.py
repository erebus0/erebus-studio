r"""Run a shell command on the Erebus Studio EC2 via SSM and print output."""
from __future__ import annotations
import json, os, sys, time
from pathlib import Path
import boto3

ROOT = Path(__file__).resolve().parent.parent
os.environ["AWS_SHARED_CREDENTIALS_FILE"] = str(ROOT / ".secrets" / "aws_credentials")
REGION = "ap-south-1"

def main() -> int:
    cfg = json.loads((ROOT / "config" / "studio_ec2.json").read_text())
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    iid = cfg["instance_id"]
    if len(sys.argv) > 1 and sys.argv[1] == "-":
        command = os.environ["SSM_COMMAND"]
    else:
        command = sys.argv[1] if len(sys.argv) > 1 else "hostname"
    timeout = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    ssm = boto3.Session(region_name=REGION).client("ssm")
    resp = ssm.send_command(InstanceIds=[iid], DocumentName="AWS-RunShellScript", Parameters={"commands": [command]}, TimeoutSeconds=timeout)
    cid = resp["Command"]["CommandId"]
    deadline = time.time() + timeout + 30
    while time.time() < deadline:
        time.sleep(3)
        try:
            inv = ssm.get_command_invocation(CommandId=cid, InstanceId=iid)
        except Exception:
            continue
        status = inv.get("Status")
        if status in ("Success", "Failed", "Cancelled", "TimedOut"):
            print("STATUS:", status)
            out = (inv.get("StandardOutputContent") or "").strip()
            err = (inv.get("StandardErrorContent") or "").strip()
            if out: print(out)
            if err: print("STDERR:", err, file=sys.stderr)
            return 0 if status == "Success" else 1
    print("Timed out waiting for SSM command")
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
