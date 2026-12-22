# Security Policy

## Supported versions

VISOR is an experimental project and does not currently publish a formal supported-version schedule. Please report vulnerabilities affecting the latest code on the `main` branch.

## Reporting a vulnerability

Please do not disclose suspected vulnerabilities in public issues, discussions or pull requests.

Use GitHub's private vulnerability reporting feature for this repository, if enabled:

1. Open the repository on GitHub.
2. Select the **Security** tab.
3. Choose **Advisories** and then **Report a vulnerability**.
4. Provide the affected component, impact, reproduction steps and any relevant logs or proof of concept.

If private vulnerability reporting is unavailable, contact the repository owner privately through GitHub. Do not include secrets, personal data or exploit details in a public issue.

## What to include

- A concise description of the vulnerability.
- Affected files, endpoints, versions or commit.
- Steps to reproduce and expected versus actual behaviour.
- Potential impact and any known mitigations.
- Your preferred contact method, if follow-up is needed.

## Response

The maintainer will acknowledge and assess reports as promptly as practical. A fix, disclosure timeline or security advisory will be coordinated based on severity, reproducibility and maintainer capacity. No fixed response-time SLA is currently offered.

## Security considerations

VISOR accepts uploaded video files and stores job metadata and generated artifacts on the API server's local filesystem. The current backend is intended for local experimentation and is not ready for unrestricted public multi-user deployment. Do not expose it to untrusted traffic without adding appropriate authentication, rate limiting, storage isolation, resource limits and operational monitoring.

Never include API keys, passwords, access tokens, private videos or other sensitive data in issue reports or repository commits.
