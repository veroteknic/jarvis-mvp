# Project JARVIS — Product Vision

**Date:** 2026-11-29  
**Status:** Planning baseline (docs only; no production code changed in this task)  
**Inputs:** Current `jarvis/` repo, existing docs (`ARCHITECTURE_AUDIT.md`, `PROPOSED_ARCHITECTURE.md`, `SECURITY_MODEL.md`, `CARLA_*` docs), Git state, and master vision brief.

## 1. Product Identity

### JARVIS
JARVIS is the overall personal intelligence system: a persistent, context-aware assistant that understands the user's world, maintains continuity, interacts with devices and services, and helps manage tasks and objectives. It should feel like a consistent presence across devices, not a chatbot opened only for one-off answers.

### CARLA
**CARLA — Cognitive Autonomous Reasoning & Learning Architecture** — is the intelligence, reasoning, conversational identity, and orchestration layer powering JARVIS.

CARLA is not a model wrapper. Identity, personality, memory, context, permissions, and tools remain separate from the underlying AI provider/model. Switching providers or models must not fundamentally change CARLA.

## 2. Long-Term Vision

JARVIS should eventually:

- Understand user context and history across sessions and devices.
- Maintain useful, explainable long-term memory.
- Communicate naturally and consistently.
- Be accessible from desktop, laptop, phone, tablet, and browser.
- Interact with the operating system, applications, files, and services through policy-controlled tools.
- Perform tasks, not merely explain them.
- Maintain objectives and make progress over time.
- Take initiative when appropriate, with user control.
- Operate using local and cloud intelligence with transparent routing.
- Provide transparency, auditability, and revocable control.

**Always available does not mean always talking.** CARLA may run in the background, surface relevant information, continue authorised work, and respond when approached.

## 3. Core Principles

### 3.1 Persistent identity
CARLA's identity is stable across provider, model, device, interface, and conversation session. Provider configuration is runtime config; persona/interaction mechanics are product behavior.

### 3.2 Genuine conversational ability
Natural, context-sensitive conversation: compact when appropriate, clear when needed, comfortable with short exchanges, no reflexive filler, no repetitive questioning. Use `docs/CARLA_PERSONALITY.md` and `docs/CARLA_CONVERSATIONAL_GUIDE.md` as interaction-mechanics references, not imitation targets.

### 3.3 Persistent memory
Memory is more than transcript. It must support relevant retrieval, provenance, confidence, correction/supersession, retention/deletion controls, and "why do you believe this?" explainability.

### 3.4 Balanced initiative
CARLA can suggest, notice, continue authorised work, and maintain objectives. Initiative is governed by permissions, context, user preferences, and approval checkpoints. No unrestricted autonomy.

### 3.5 User control and trust
No silent permission expansion, no unrestricted computer access, no unapproved external actions, no hidden cloud transmission of private information. Sensitive operations are auditable; permissions inspectable and revocable.

## 4. Target User Experience

### Host experience (primary Windows PC)
- Install CARLA Host on the main PC.
- CARLA backend runs persistently, independent of the desktop window.
- Electron desktop app provides chat, status, settings, memory/permission/device management, notifications, and updates.
- Local/cloud AI providers are configured on the host; keys/config never leave host.

### Client experience (other devices)
- Install CARLA Client or open PWA/browser.
- Pair/authenticate to existing host over LAN/Tailscale.
- Same identity, conversations, memory, objectives, and permissions model.
- Client is an interface; no independent authoritative DB or CARLA identity.

### Everyday interaction
- Short messages get short replies.
- Technical tasks get structured, accurate help.
- Background work can continue after UI closes/disconnects.
- Sensitive actions ask before acting.
- Activity/history shows what CARLA did and why.

## 5. Non-Goals

- Not a chatbot wrapper with a personality prompt.
- Not a cloud-only SaaS; local-first host is core.
- Not multiple independent assistant installs syncing ad hoc.
- Not unrestricted autonomous computer control.
- Not Electron-as-mobile-framework; mobile uses responsive PWA/native-later path.
- Not Tailscale as a substitute for application authentication.
- Not premature microservices/plugin ecosystem before core reliability.
- Not destructive self-updates or silent data migration/loss.
- Not exposing CARLA publicly by default.

## 6. Constraints & Reality Checks

- **Hardware:** Ryzen 5 5600, RX 6600 8GB, Windows 11. Local models must be small/quantized and benchmarked; AMD/Windows acceleration is variable. Cloud fallback remains necessary for heavier tasks.
- **Current repo:** Working MVP slice with useful foundations and significant trust/host/multi-device gaps. Preserve and evolve; do not rewrite.
- **Security:** Current state has no real auth and should not be treated as remote-safe. Central-host work must include auth before LAN/Tailscale exposure.
- **Delivery:** Prioritise working vertical slices over architecture-only work.
