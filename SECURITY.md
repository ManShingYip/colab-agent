# Security

## Reporting

Open a [private security advisory](https://github.com/ManShingYip/colab-agent/security/advisories/new)
rather than a public issue. If you cannot, email the maintainer listed in `pyproject.toml`.
Expect an acknowledgement within a week.

Please include: version (`colab-agent --version`), how the proxy was exposed
(tunnel type), and the smallest reproduction you have. **Do not include a live token** —
rotate it first.

## Threat model

`colab-agent` assumes:

* The public URL **is** discoverable. Cloudflare quick tunnels appear in certificate
  transparency logs within minutes; assume scanners already have it.
* The tunnel provider and the VM host can see traffic in plaintext. Do not send secrets,
  personal data, or confidential material.
* The local machine is trusted. `secrets.json` is `0600`, but it is not encrypted at rest.

It does **not** claim to protect you from:

* A compromised laptop (the token is there in plaintext).
* A malicious model or model file.
* Anything you paste into a notebook and commit.

## What the proxy enforces

| Control | Behaviour |
|---|---|
| Token required | `AGENT_TOKEN` unset → the process exits unless `--insecure` |
| Constant-time compare | `hmac.compare_digest`, no length or prefix leakage |
| Uniform failure | every auth failure returns a bare `401` |
| Audit trail | one JSON line per request in `PROXY_LOG` |
| Loopback upstream | the model server binds `127.0.0.1`; only the proxy is exposed |
| No docs endpoint | `/docs`, `/redoc`, `/openapi.json` are disabled |

## Rotation

Re-running the notebook's first cell generates a new token; the proxy is restarted by the
next cell. Then:

```bash
colab-agent set <id> --token <new-token>
colab-agent probe --update
```

Old tokens stop working as soon as the proxy restarts.

## Known limitations

* **SSE streaming is not rate-limited.** A leaked token can saturate the GPU until you
  notice. Rotate, and watch the access log.
* **No per-client tokens.** One token per endpoint. If you need attribution, front the
  proxy with something that issues keys — that is LiteLLM's job, not this project's.
* **Cloudflare quick tunnels are ephemeral by design.** They are not a substitute for a
  named tunnel with access policies if you need long-lived exposure.
