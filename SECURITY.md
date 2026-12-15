# Security and Privacy

## Local first
- `haparchida-aec-orchestrator` runs on your machine. The core reads and writes plain files in a project folder and makes no network calls unless you turn on local AI.
- Local AI is off by default. When you turn it on (`sync --llm lmstudio|ollama|openai`), it accepts loopback servers only (`127.0.0.1`, `::1`, `localhost`). A non-loopback URL is refused before anything is sent.
- Cards and registries must not contain absolute paths, e-mail addresses or person names. `validate` rejects paths and e-mail addresses; it cannot recognise person names, so check the cards before you share them.
- A name hash (`provenance.actor_hash`) is written only when the project sets its own secret `provenance_salt`. Keep the salt out of shared folders: anyone who has it can test names against the hashes.

## Reporting a vulnerability
Please report security issues privately through GitHub Security Advisories, not in a public issue with project data.
