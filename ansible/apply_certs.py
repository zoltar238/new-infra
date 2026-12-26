import fcntl
import hashlib
import json
import subprocess
from pathlib import Path

DEPLOYMENT_DIR = Path("/etc/traefik-swarm")
CERTBOT_DIR = DEPLOYMENT_DIR / "certbot"
SERVICE_NAME = "traefik_traefik"


def ensure_swarm_object(kind, name, content):
    inspected = subprocess.run(
        ["docker", kind, "inspect", name], capture_output=True, check=False
    )
    if inspected.returncode != 0:
        subprocess.run(
            ["docker", kind, "create", name, "-"], input=content, check=True
        )


def issue_certificate(base, email):
    subprocess.run(
        [
            "certbot", "certonly", "--non-interactive", "--agree-tos",
            "--keep-until-expiring", "--dns-cloudflare",
            "--dns-cloudflare-credentials", str(DEPLOYMENT_DIR / "cloudflare.ini"),
            "--config-dir", str(CERTBOT_DIR),
            "--work-dir", str(DEPLOYMENT_DIR / "certbot-work"),
            "--logs-dir", "/var/log/traefik-certbot",
            "--cert-name", f"wildcard-{base}", "--email", email, "-d", f"*.{base}",
        ],
        check=True,
    )


def certificate_secrets(domain):
    lineage = CERTBOT_DIR / "live" / domain
    domain_id = hashlib.sha256(domain.encode()).hexdigest()[:16]
    cert_paths = {}
    mounts = []

    for field, filename in (("certFile", "fullchain.pem"), ("keyFile", "privkey.pem")):
        content = (lineage / filename).read_bytes()
        version = hashlib.sha256(content).hexdigest()[:20]
        target = f"traefik-{domain_id}-{filename}"
        name = f"{target}-{version}"
        ensure_swarm_object("secret", name, content)
        cert_paths[field] = f"/run/secrets/{target}"
        mounts.append({"source": name, "target": target, "mode": 0o400})

    return cert_paths, mounts


def service_spec(name):
    result = subprocess.run(
        ["docker", "service", "inspect", "--format", "{{json .Spec}}", name],
        capture_output=True, text=True, check=False,
    )
    if result.returncode == 0:
        return json.loads(result.stdout)
    if f"no such service: {name}" in result.stderr:
        return {}
    raise RuntimeError(result.stderr.strip())


def deploy_stack(overrides):
    subprocess.run(
        [
            "docker", "stack", "deploy", "--resolve-image", "changed", "--detach=false",
            "--compose-file", str(DEPLOYMENT_DIR / "compose.yaml"),
            "--compose-file", "-", "traefik",
        ],
        input=json.dumps(overrides), text=True, check=True,
    )


def apply():
    settings = json.loads((DEPLOYMENT_DIR / "acme.json").read_text())
    base = settings["base_domain"]
    # Leave the running stack untouched if issuance or renewal fails.
    issue_certificate(base, settings["email"])
    cert_paths, mounts = certificate_secrets(f"wildcard-{base}")

    # JSON is also valid YAML for the Traefik file provider.
    tls_config = json.dumps({"tls": {"certificates": [cert_paths]}}).encode()
    config_name = f"traefik-tls-{hashlib.sha256(tls_config).hexdigest()[:20]}"
    ensure_swarm_object("config", config_name, tls_config)
    overrides = {
        "version": "3.8",
        "services": {
            "traefik": {
                "configs": [{"source": config_name, "target": "/etc/traefik/tls.yaml"}],
                "ports": ["80:80", "443:443"],
                "secrets": mounts,
            },
        },
        "configs": {config_name: {"external": True}},
        "secrets": {mount["source"]: {"external": True} for mount in mounts},
    }
    previous_spec = service_spec(SERVICE_NAME)
    deploy_stack(overrides)

    if service_spec(SERVICE_NAME) != previous_spec:
        print("Traefik service updated")


if __name__ == "__main__":
    with (DEPLOYMENT_DIR / "apply.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        apply()
