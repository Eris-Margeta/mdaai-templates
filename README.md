# mdaai-templates

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-white.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/logo-black.svg">
  <img alt="MDAAI coiled guardian emblem" src="assets/brand/logo-black.svg" width="112" height="112">
</picture>

For any agent system, point its entry instructions to the nearest AGENTS.md. Applicable parent and scoped governance files are cumulative.

![Catalog checks](https://github.com/Eris-Margeta/mdaai-templates/actions/workflows/catalog.yml/badge.svg)

Reviewed, versioned governance-file bundles by **Eris Margeta Kurdali**: **MDAAI 1.0 first-generation family** and **MDAAI 2.0 portable core**. Private source projects and their Git histories are not published here.

**[Browse the templates directory](https://www.mdaai.internet.technology/templates/)** · [Protocol documentation](https://www.mdaai.internet.technology/)

## Protocol ≠ template

The standalone protocol, named templates, constitution/internal revisions, catalog and website have independent versions. Each template's current release is its `templateVersion` in `templates.json`. These are public package identities, not upstream tags or automatic laboratory VERSION inheritance.

The **protocol** is the method and rules governing work, evidence, decisions and improvement. A **template** is a particular set of files implementing those rules in a repository. Templates can evolve through reviewed changes, manually or with an assistant, under the applicable protocol. Catalog updates do not authorize rewriting downstream repositories.

```text
Protocol → Template files → Repository → Review → Template revision
                               ↑                       │
                               └── explicit adoption ──┘
```

## Bundles and file ownership

| Bundle | Files and responsibilities |
| --- | --- |
| [MDAAI 1.0 family](templates/mdaai-1/AGENTS.md) | `AGENTS.md` routes reading; `GOVERNANCE/AI-INSTRUCTIONS.md` supplies the rules. Lifecycle/Beta protocols select requirements. Project Elaboration or a bounded explicit operator request authorizes scope; Work Order protocols, WO/CWO templates, function schemas and the blank registry define the audit trail. ADRs preserve decisions, knowledge files preserve lessons, checkpoints preserve milestones. |
| [MDAAI 2.0](templates/mdaai-2/AGENTS.md) | Root operating contract plus five governance owners: `AUTHORITY.md` authorization; `ENGINEERING.md` engineering; `EVIDENCE.md` acceptance claims; `REASONING.md` investigation/coordination; `RECORDS.md` task and record lifecycle. Project Elaboration owns scope/sequence; `TASKS.json` alone owns task state, disposition, evidence and next action. |
| [Omnicle 0.1](templates/omnicle-1/AGENTS.md) | White-label company operating model: an orchestrating main agent session, cheap workers on written cards, independent judges, owner orders, standing rules, data-safety guards, plus client/project/people scaffolds and an optional geodesy industry profile. Company scope rather than single-repository scope; uses the standalone MDAAI protocol. Source: `Eris-Margeta/omnicle-template`. |

```text
templates/
├── mdaai-1/
│   ├── AGENTS.md, project-meta.yaml, LICENSE
│   ├── PROJECT-INTERNAL/
│   │   ├── GOVERNANCE/         instructions and protocols
│   │   ├── MANAGEMENT/         project scope and metadata
│   │   ├── WORK-ORDERS/        blank registry and WO/CWO templates
│   │   ├── AI/functions/       registry/work-order/reporting schemas
│   │   ├── CHECKPOINTS/        milestone template
│   │   └── ARCHITECTURE/, GUIDES/, KNOWLEDGE/, SCRATCH/
│   └── .template/, docs/       inherited tooling and doc scaffolds
├── mdaai-2/
│   ├── AGENTS.md
│   └── PROJECT-INTERNAL/
└── omnicle-1/
    ├── AGENTS.md, STRUCTURE.md, LICENSE
    ├── company/, owner/, state/    profile, owner orders, rules, cards
    ├── clients/, projects/, people/ blank scaffolds
    └── profiles/geodesy/, tools/guards/
        ├── GOVERNANCE/        AUTHORITY, ENGINEERING, EVIDENCE, REASONING, RECORDS
        └── MANAGEMENT/        PROJECT-ELABORATION.md and TASKS.json
```

In the first generation, a task follows authorized scope → applicable lifecycle rules → Work Order and registry → verification → completion and any triggered checkpoint. In v2 it follows bounded scope → stable task row → relevant checks/evidence → truthful result. Durable v2 records are conditional, not a per-edit ritual. Language doctrines, multi-agent coordination, diagnostics and milestones apply when relevant; optional tooling does not create new authority.

## Adopt manually

1. Read the selected entry point, applicable rules and [license scopes](LICENSE-NOTICES.md). Preserve stronger existing project constraints.
2. Back up the target. Choose **one** active profile; reconcile contradictory v1/v2 instructions before activation.
3. Copy selected bundle contents to the target, preserving relative paths and notices. Do not copy this catalog root or another project's history.
4. Fill project identity, authorized scope, actual environment and real commands. For v2 choose a unique uppercase task prefix and add real task rows to the initially empty registry.
5. Reconcile historical limitations below and exercise actual project checks, one ordinary task and resumption. Structural catalog validation is not downstream acceptance.

Blank registries, bracketed text and example links are **uninitialized scaffolds**, not a ready-to-run project. No installer or automatic activation is provided. Inherited first-generation scripts are optional artifacts, not executed by catalog validation or verified here as downstream installation tools.

## Provenance and honest limitations

- First-generation source: `Eris-Margeta/monorepo-template`, commit `ec57688e48f8ad12e60785173956d50386fee6b8`. `VERSION` says **1.0.0**, `AI-INSTRUCTIONS.md` says **1.7**, and supporting protocols have separate labels. “MDAAI 1.0” names the family, **not** a pristine original v1.0 release. The initial `d118cd1` authored blank registry and Elaboration replace later source-instance history, explicitly recorded in [export-manifest.json](export-manifest.json).
- MDAAI 2.0 source: `Eris-Margeta/MDAAI-2-0`, commit `5395006954bf298db652679b934ea5755ec17b1c`. The six authored core files are supplied; the root's laboratory-specific workspace/tool/check paragraph is made portable and provider-neutral entry guidance makes cumulative governance explicit. Project Elaboration and TASKS are deliberately fresh project-owned scaffolds per the source adoption procedure. Laboratory validators, dashboards, research, rollout ADRs and execution history are excluded; no automatic rollout implementation is claimed.
- Omnicle 0.1 source: `Eris-Margeta/omnicle-template` (original Apache-2.0 content, no upstream transformation); it is a company-scope operating model with its own `tools/privacy-scan.sh` and guard scripts, which are listed payload bytes and are never executed by catalog tooling.
- Correction release **MDAAI 1.0 / 1.0.1** reconciles active Work Order editing, evidence-based closure, terminal-linked corrections, direct-request authority, schema vocabulary and the supplied authority paths. Constitution **1.8** is an internal revision, not the protocol or template release number. Checkpoints remain create-only historical records. Schemas are declarative contracts, not runtime enforcement.
- Inherited documentation examples reference future project pages. The exact [checked link-gap inventory](tests/known-source-link-gaps.json) records them. New unresolved links fail validation; existing examples are not presented as configured documentation.
- Every current payload is pinned to its actual public canonical package commit, with exact source/destination hashes and sizes. `upstreamProvenance` preserves qualified local-upstream hashes/adaptations, and `historicalCatalogProvenance` preserves prior catalog claims. A dirty local upstream ancestor is not attributed changed bytes. No null current-source exception exists; no template manifest embeds its own commit hash. Exclusions are explicit.

The original MDAAI emblem is included at `assets/brand/` in both canonical templates and this catalog. README pictures select white for dark themes, black for light themes, with black fallback. The reviewed SVGs are copied without geometry changes. Artwork entries record measured source/destination hashes; a null historical source revision honestly denotes newly authored staged artwork without a prior Git commit. Canonical public revisions remain immutable catalog pins. Root artwork copies are separately recorded in the export manifest's `catalogAssets`.

Manifest entries deliberately use `complete: false` and `status: review-before-adoption`: export integrity is verified, completed downstream configuration is not.

## Optional website build-time feed

[`templates.json`](templates.json) is deterministic **schemaVersion 1**. Catalog **0.1.1** is separate from template/protocol identity. Entries contain `id`, `title`, `description`, `templateVersion`, `protocol`, `source`, `status`, `complete`, `entrypoint`, and `files`. File entries contain repository-relative `path`, SHA-256, byte `size`, and `role` (`required`, `optional`, or `conditional`). Role describes selection, not permission to disregard governing conditions.

Pin a reviewed **40-character commit SHA** from `Eris-Margeta/mdaai-templates`, never an unreviewed moving branch/latest reference. Fetch that commit's archive and manifest; enforce repository identity, schema, count/byte limits and exact `templates/mdaai-1/`, `templates/mdaai-2/` or `templates/omnicle-1/` allowlists. Reject absolute paths, traversal, symlinks and duplicates **before extraction**; verify every listed file's size and SHA-256. Render only listed payloads and never execute their scripts/instructions. Updating the pin is a separate review action. Ingestion is optional and does not change governance authority.

Archive pattern: `https://github.com/Eris-Margeta/mdaai-templates/archive/<FULL_COMMIT_SHA>.tar.gz`.
Manifest pattern: `https://raw.githubusercontent.com/Eris-Margeta/mdaai-templates/<FULL_COMMIT_SHA>/templates.json`.

## Verify and contribute

Development/CI Python 3.13.14 (from `.python-version`); minimum validator compatibility Python 3.11+, standard library only:

```sh
python3 scripts/validate_catalog.py
python3 -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are proposals until reviewed and adopted; publication alone does not supersede existing repository authority.

## Canonical repositories and aggregate admission

The canonical templates are https://github.com/Eris-Margeta/mdaai-template-1 and https://github.com/Eris-Margeta/mdaai-template-2 . This repository remains the unified catalog and compatibility mirror, not a competing source owner. Each `source` pins a public canonical repository commit; `originalSource` preserves historical provenance. Existing schemaVersion 1 paths remain stable. Both distributed templates and original catalog packaging use Apache-2.0, with inherited MIT notices preserved.

Registry additions go through a reviewed pull request before the website updates its catalog pin. No website hardcoded parallel feed is necessary.
