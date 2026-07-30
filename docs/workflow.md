# Development workflow

How every change to this project is made: spec-driven planning, a build loop
with an **independent QA agent**, and a **human review gate** on the PR.

- **You** own the decision gates (design forks, plan approval, PR review).
- **AI** does the work and critiques itself (build + QA agent + verify).
- **GitHub** holds the paper trail (epic, issues, PR, protected `main`).

A whole epic is many passes through the build loop — one per issue, in
dependency order — before a single PR goes up for review.

```mermaid
flowchart TD
  subgraph S1["1 · Spec"]
    I["Interview — you decide design forks"]:::you
    P["Plan approved — your gate"]:::you
    F["Epic + issues filed (deps wired)"]:::gh
  end
  subgraph S2["2 · Build loop (per issue)"]
    B["Feature branch (main is protected)"]:::gh
    BU["Build the slice"]:::ai
    QA["QA agent — independent adversarial review"]:::ai
    FV["Fix + verify (tests + live run)"]:::ai
  end
  subgraph S3["3 · Ship"]
    PR["Open PR"]:::gh
    RV["Review the diff — your gate"]:::you
    M["Merge + tidy (issues auto-close)"]:::gh
  end

  I --> P --> F --> B --> BU --> QA --> FV
  FV -->|until clean| BU
  FV --> PR --> RV --> M

  classDef you fill:#EEEDFE,stroke:#534AB7,color:#26215C;
  classDef ai fill:#E1F5EE,stroke:#0F6E56,color:#04342C;
  classDef gh fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A;
```

**Legend** — 🟪 you (decision gate) · 🟩 AI / agent step · ⬜ GitHub artifact

## Why the QA agent matters

It's a *separate* agent that only sees the diff and is told to attack it — so it
can't inherit the builder's blind spots. It has caught real bugs before they
ever reached review: an ASCII-locale crash in the scheduled job, a
pessimistic-prediction logic error, and a heart-rate outlier that would have
silently disabled a feature. Its findings loop back into *fix → verify* until
clean, so the PR you review is already hardened.
