# AI Assistance Disclosure
CS3001 Computer Networks — Project No. 20

In accordance with academic integrity guidelines, this document discloses the use of AI tools during the development of this project:

- **AI Assistants Used**:
  - **Antigravity (Google DeepMind)** assisted with code generation, test scaffolding, bash namespace automation, and documentation formatting.
  - **Claude (Anthropic)** assisted with project planning, experimental design review, and diagnostic verification steps.
- **Human Review & Verification**:
  - The project team reviewed, modified, and tested all source files, scripts, and benchmark pipelines.
  - All measurements, latency numbers, packet captures, routing tables, and test results in this repository were empirically executed and collected inside a real Ubuntu on WSL2 Linux network-namespace testbed; no data was fabricated.
- **Local Offline Explainer (`explainer/explain.py`)**:
  - The post-run log explainer performs deterministic fact extraction from `logs/proxy_decisions.jsonl` and `logs/server_access.jsonl`, and optionally queries a local Ollama instance (`http://localhost:11434`, default `phi3:mini`, `temperature=0.1`) with a deterministic `[template mode]` fallback when Ollama is offline.
