# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in this project, please **do not** open a public issue.

Instead, please report it privately via [GitHub Security Advisories](https://github.com/MightyNight/NanoPi-Bypass-Router-Kit/security/advisories/new) or contact the maintainer directly.

Please include:
- A clear description of the vulnerability and potential impact
- Steps to reproduce or a minimal proof of concept
- Any suggested remediation, if available

## Handling Credentials & Subscriptions

- Never commit `deploy.env`, `subscription.url`, SSH private keys, or live `config.yaml` files.
- Keep `/etc/mihomo/config.yaml` and `/etc/mihomo/subscription.url` readable only by `root` (`chmod 600`).
