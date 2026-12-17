# Runbook 02: Network, DNS, TLS & Proxy Failures

| Field | Value |
| :--- | :--- |
| **Category** | Network / Connectivity |
| **Severity** | P1 / SEV-2 |
| **Error Codes** | `PVS-NET-001`, `PVS-NET-002`, `PVS-NET-003`, `PVS-NET-004`, `PVS-NET-005`, `PVS-NET-006` |
| **CLI Filter** | `pvs-diagnose --category=network --timeout=60 --verbose` |

## Symptoms

- `NetworkError`, `httpx.ConnectTimeout`, `httpx.ReadTimeout`, or `socket.gaierror`
- `ssl.SSLCertVerificationError: CERTIFICATE_VERIFY_FAILED`
- HTTP `407 Proxy Authentication Required` or connection refused on loopback/egress

## Impact

- Agent steps time out before completing LLM calls or external integrations (Jira, Mixpanel, Vault).
- p95 latency spikes and triggers SLO error budget burn alerts.

## Quick Diagnosis

```bash
# Run all 9 network diagnostic checks with extended timeout
pvs-diagnose --category=network --timeout=60 --verbose --fix

# Optional live external reachability check
pvs-diagnose --category=network --live --timeout=45

# Inspect proxy and TLS CA environment variables
python -c "import os, ssl; print({k: os.getenv(k) for k in ('HTTP_PROXY','HTTPS_PROXY','NO_PROXY','SSL_CERT_FILE')}); print(ssl.get_default_verify_paths())"
```

## Common Root Causes & Remediation

### Cause 1: Corporate Proxy or Missing `NO_PROXY` Entries
Internal Kubernetes service calls or `localhost` traffic routed through an external proxy fail or time out.

```bash
export NO_PROXY="localhost,127.0.0.1,.svc,.cluster.local,169.254.169.254"
pvs-diagnose --category=network
```

### Cause 2: Outdated or Untrusted TLS CA Bundle
Custom corporate TLS inspection proxies require appending the enterprise root CA rather than disabling TLS verification.

```bash
# Point Python/httpx to the combined CA bundle
export SSL_CERT_FILE="/etc/ssl/certs/ca-bundle-with-corp.pem"
export REQUESTS_CA_BUNDLE="${SSL_CERT_FILE}"
pvs-diagnose --category=network --verbose
```

### Cause 3: Kubernetes NetworkPolicy / VPC Egress Block or DNS Failure
Zero-Trust `NetworkPolicy` restricts outbound traffic to port 443 (LLM APIs/PrivateLink) and port 53 (CoreDNS).

```bash
# Verify CoreDNS and egress NetworkPolicy in EKS
kubectl get pods -n kube-system -l k8s-app=kube-dns
kubectl get networkpolicy -n pvs
```

## Verification & Prevention

- Never disable TLS certificate verification (`verify=False`) in production.
- Use AWS PrivateLink VPC endpoints for Bedrock, Secrets Manager, and ECR.
- Enforce `NetworkFilter` allow-lists that permanently block IMDS (`169.254.169.254`).

## Escalation

If CoreDNS or VPC NAT Gateway drops packets across nodes, escalate to Cloud Networking / SRE On-Call and consult [Emergency Procedures](../emergency_procedures.md).

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
