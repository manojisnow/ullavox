# Domain glossary

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

| Term | Meaning |
| --- | --- |
| Ask / Chat | Ordinary model conversation, optionally streamed |
| Research / application Agent | Durable, bounded task using permitted files/web evidence |
| Delivery agent | Repository workflow role producing planning/code/review artifacts |
| Conversation | Persisted chat identity, transcript and per-chat settings |
| Model context | Bounded input sent for a particular model execution; not the entire stored transcript |
| Preferences | Explicit saved defaults for how responses should be shaped |
| Project | A group of chats with its own instructions and explicit notes |
| Project note / memory | User-authored or explicitly saved note; the API uses memories terminology |
| Local owner | Internal identity used to scope records; not HTTP authentication |
| Context used | Report of included/omitted inputs and versions for an execution |
| Retained file | Text attachment available to subsequent Research tasks in the same conversation |
| Files only | Research scope that disables web tools; it does not force local inference |
| Evidence | Actual attached/retrieved material and execution records; not an agent's unsupported assertion |
| Contract | Identified current observable rule, reviewed alongside behavior changes |
| Decision record | Significant rationale and tradeoff, with status and supersession links |
| Baseline | Exact implementation revision used for comparison or verification |

See [product](product.md), [context contracts](contracts/context-and-data.md),
[Research contracts](contracts/research.md) and [decisions](decisions/index.md).
