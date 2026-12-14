# Project: Constraint Engineering Harness Framework

## Architecture
A malleable Harness framework for AI Coding Agents to reshape model behavior motivation via cognitive scaffolding, AST architecture gates, unanchored independent adjudication, and strict dogfooding.

### System Layering (Unidirectional, Strict L0 ~ L6)
- **L0: Foundation (`harness/foundation/`)**: Core domain types, immutable models, crash-safe atomic file operations (`atomic_io.py`), shared Markdown lexical scanning primitives (`markdown_scan.py`), and fail-fast exception hierarchy. Zero external dependencies.
- **L1: Config & Syntax/AST Parsing (`harness/config/`, `harness/ast/`)**: Strict bidirectional peer isolation (`config` and `ast` cannot import each other):
  - `harness/config/`: YAML/JSON configuration loading & fail-fast schema validation.
  - `harness/ast/`: Dual-engine parser adapter (`StandardAstParser` based on Python `ast` + `tokenize`, optional `TreeSitterParser`), module classifier, and repository AST index.
- **L2: Architecture Guards & Ratchet (`harness/rules/`)**: 13 default static architecture & test-contract rules (`DocstringRule`, `CleanlinessRule`, `PureInitRule`, `MechanicalSlicingRule`, `FailFastRule`, `LayeringRule` with L1 peer isolation, `CycleDetectionRule` via Tarjan, `PrivateSymbolRule`, `PrimitivesRule` for `atomic_io_allowed_paths` & `subprocess_allowed_paths`, `ModuleBudgetRule`, `FunctionBudgetRule`, `AntiCheatRule`, `TestContractRule`), plus `RatchetEngine` (`ratchet.py`) for monotonic baseline migration.
- **L3: Dynamic Perception & Interception (`harness/perception/`)**: Runtime command classifier, purposeless self-check detector (hash checks, unconstrained test runs, duplicate checks), heuristic question generator, and smart tiered routing (Fast-Path vs Strict-Gate).
- **L4: Unanchored Independent Adjudication (`harness/adjudication/`)**: Unanchored independent modeling engine (Counterfactual Baseline), 5 surgical blades evaluator (root cause, abstraction granularity, evolution thoroughness, complexity ROI, independent verification), Issue/PR/Review contract parser & validator (`contract_parser.py`, `contract_validator.py`, `review_validator.py`), unified review prompt bundle builder (`prompt_bundle.py`), repository AST auditor, optional LLM client, and 4-state inverted pyramid formatter.
- **L5: Case Registry & Knowledge Base (`harness/cases/`)**: Anti-pattern case database, trophy registry CLI/API, persistent JSONL store, and Few-Shot guidance injection.
- **L6: CLI & Agent Lifecycle Hooks (`harness/cli/`)**: Command-line interface dispatcher, idempotent project bootstrapper (`bootstrap.py`), check/baseline runner, Issue/PR/Review contract-check runner (`contract_runner.py`), review runner (`--emit-prompt` / `--draft` / `--use-llm` / `--no-llm` / `--max-diff-chars` / `--pr-id`), and agent lifecycle hook adapters (Claude Code, Codex, Antigravity).

## Spec Governance & Maintenance Decisions

1. **Contract Layering & SSOT Sync**:
   - Source contracts under `specs/` follow a universal-kernel + pluggable-stack-pack layout: 2 resident contracts (`engineering_contract.md`, `communication_contract.md`), 1 pluggable stack pack (`packs/python_cli.md`), and 3 on-demand workflow contracts (`issue_contract.md`, `pr_contract.md`, `review_contract.md`).
   - All rules use unified semantic short IDs (`R-ONTOLOGY`, `R-SSOT`, `R-FIRST-PRINCIPLES`, `R-MIN-VERIFY`, `R-COHESION`, `R-ALIGNMENT`, `R-FAIL-FAST`, `R-SECURITY`, `R-RELIABILITY`, `R-TEST`, `R-COMM`, `R-WORKFLOW`), replacing legacy numbered section references.
   - `harness/cli/bootstrap.py` routes `AGENTS.md` managed injection between `_render_square_specs_pointer_block()` (when both resident `specs/` contracts exist) and `_render_square_markdown_block()` (self-contained summary for external repos), while `CLAUDE.md` uses a minimal pointer block delegating to `AGENTS.md` as SSOT.
2. **Natural-Language Non-Gating Boundary**:
   - `specs/communication_contract.md` (`R-COMM`) is enforced strictly through source contracts, managed prompt injection, and human/LLM review.
   - **Hard boundary**: Never implement vocabulary blacklists or regex static gates against natural-language dialogue prose inside `square check` or `square hook` (mechanical prose filtering produces false positives on legitimate causal reasoning and encourages obfuscated phrasing). Deterministic runtime blocking is strictly scoped to Shell command PreToolUse hooks (`harness/perception/` + `harness/cli/hooks.py`).
   - Consistently, `DocstringRule` checks only for a non-empty opening responsibility sentence (without any conjunction blacklist), and `TestContractRule` warns against raw file-IO literal assertions on natural-language docs.
3. **`BadMotivationType` Cross-Domain Mapping**:
   - Reuses `harness/foundation/types.py` `BadMotivationType` across engineering and communication failure modes: jargon compression / connector stripping → `CHEATING_COMPRESSION`; vacuous disclaimers / hash sweeps → `DEFENSIVE_ANXIETY`; flattery / performative apologies / rubber-stamping → `SYCOPHANCY`; raw stack dumps / micro-permissioning → `BUCK_PASSING`.
4. **Static Primitives, Ratchet Governance & Review Prompt Export**:
   - **`PrimitivesRule` (`primitives_single_entry`)**: Restricts crash-safe file replacement (`os.replace` / `os.rename` / `Path.replace` / `Path.rename`) to `rules.atomic_io_allowed_paths` (Square repo: `harness/foundation/atomic_io.py`) and OS subprocess calls (`subprocess.*`) to `rules.subprocess_allowed_paths` (Square repo: `harness/cli/`, `tests/`).
   - **`RatchetEngine` (`ratchet_regression`)**: Fingerprints blocking violations (`path::symbol`) against `.harness-baseline.json` and `rules.ratchet_ceiling` so incremental adoption blocks any new debt and requires lowering the ceiling whenever legacy debt shrinks.
   - **Review Prompt Export (`square review --emit-prompt`)**: Exports the unified system/user prompt bundle (including repository AST facts and injected anti-pattern cases) via `harness/adjudication/prompt_bundle.py` without invoking an external LLM API, enabling low-anchoring execution in an independent review session (future evolution: `--issue-spec --two-stage` physical two-stage isolation).

## Feature Inventory
Every feature from the Survey phase is mapped to its assigned milestone.
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| 1 | Core Rigor Criterion | Engineering rigor depends solely on essence, real execution, and aligned evidence — not check count or defense thickness | M1 | `specs/engineering_contract.md` |
| 2 | Domain Ontology & Abstraction | Concept attribution three questions; upward abstraction; ban on trigger-sample hardcoded branches | M1 | `R-ONTOLOGY` |
| 3 | Value Closure & Evolution | Build-and-use integration; single source of truth (SSOT); staged-delivery & public-contract deprecation boundaries | M1 | `R-SSOT` |
| 4 | First-Principles & Stop-Loss | Minimal causality/invariant check; minimal-diagnosis & 2-round stop-loss circuit breaker when core assumptions fail or complexity explodes | M1 | `R-FIRST-PRINCIPLES` |
| 5 | Minimal Verification & Answer-and-Stop | 4-element admission; single-point verification for leaf changes; direct downstream regression for L0/L1 base changes | M1 | `R-MIN-VERIFY` |
| 6 | Single Responsibility & High Cohesion | Non-empty opening docstring responsibility; ban `utils/helpers/common/misc`, mechanical slicing & `__init__.py` logic | M1 | `R-COHESION` |
| 7 | Explicit Alignment & Continuous Advance | Pre-align scope; advance under authorization; 5-item ask whitelist; candid pushback against regressions | M1 | `R-ALIGNMENT` |
| 8 | External Validation & Internal Fail-Fast | Validate at physical/trust boundaries; internal fail-fast (`getattr` walling & silent swallowing ban); explicit non-core bypass degradation | M1 | `R-FAIL-FAST` |
| 9 | Equivalence Testing & Anti-Complicity | Write thoroughly / run narrowly; 3 universal test dimensions; 5 forbidden test red lines; ban poison tests | M1 | `R-TEST`, `specs/packs/python_cli.md` |
| 10 | Communication & Workflow Contracts | Clear plain-language & anti-sycophancy communication; tiered Issue/PR/Review contracts | M1 | `R-COMM`, `R-WORKFLOW` |
| 11 | Static AST Architecture Guards | 13 default static rules (layering with L1 isolation, Tarjan cycles, private symbols, primitives single entry, budgets, cleanliness, anti-cheat, test contract) + `RatchetEngine` | M2 | `harness/rules/` |
| 12 | Dual-Engine Parser & Anti-Cheating | Tree-sitter adapter + standard ast fallback; detect semicolon chaining, nested ternaries, single-line compounds, monstrous comprehensions | M2 | `harness/ast/`, `AntiCheatRule` |
| 13 | Dynamic Perception & Heuristic Questions | Intercept purposeless hash checks, unconstrained test runs, duplicate checks; emit reflective questions | M2 | `harness/perception/` |
| 14 | Intelligent Tiered Routing | Fast-path for docs/formatting/config (<10ms) vs strict-gate for Python logic & public contracts | M2 | `harness/perception/router.py` |
| 15 | CLI & Agent Hooks Integration | CLI command dispatch, portable `square init` bootstrapper, agent lifecycle hooks (Codex, Claude Code, Antigravity) | M3 | `harness/cli/` |
| 16 | Unanchored Independent Adjudication | Counterfactual baseline modeling, 5 surgical blades, inverted pyramid output, `--emit-prompt` bundle export | M3 | `harness/adjudication/`, `specs/review_contract.md` |
| 17 | Project-Specific Malleable Configuration | YAML/JSON configuration schema for rules, primitives allowlists, ratchet ceiling, thresholds, review LLM settings | M1 | `harness/config/` |
| 18 | Anti-Pattern Trophy Case Logging Tool | Case registration CLI/API syncing to persistent JSONL registry and few-shot prompt export | M3 | `harness/cases/` |
| 19 | Framework Dogfooding Architecture | Strict L0~L6 layering (L1 `config`/`ast` isolated), zero utils, module <= 800, function <= 100, own `test_architecture.py` | M4 | `tests/test_architecture.py` |
| 20 | End-to-End Rehearsal Scenario | Simulated bad-motivation agent guided to high-quality code through interception and adjudication | M4 | `tests/e2e/` |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | Cognitive Base & Project Configuration | Engineering & communication contracts, workflow contracts, L0 foundation models, and L1 YAML/JSON malleable configuration schema (Features 1-10, 17) | none | DONE |
| M2 | AST Architecture Guards & Dynamic Gate Engine | Dual-engine AST parser (standard ast + tree-sitter adapter), anti-cheating compression detector, 13 static rules & ratchet engine, dynamic command interception & heuristic questioning, fast-path/strict-gate router (Features 11-14) | M1 | DONE |
| M3 | Unanchored Adjudication, Trophy Logging & CLI Hooks | Counterfactual baseline modeling, 5 surgical blades review, prompt bundle export, inverted pyramid report formatter, trophy case registry CLI/tool, and agent hooks integration (Features 15, 16, 18) | M1, M2 | DONE |
| M4 | Dogfooding Architecture Compliance & E2E Rehearsal | Self-guarding `test_architecture.py`, E2E rehearsal scenario simulation, 100% pass of E2E test suite, and Tier 5 adversarial coverage hardening (Features 19, 20) | M1, M2, M3 | DONE |
| E2E | Opaque-Box E2E Testing Track | Independent requirement-driven test infrastructure and Tiers 1-5 comprehensive test suite across all 20 features | none (parallel) | DONE |

## Interface Contracts

### L0 Foundation & L1 Config (`harness/foundation/`, `harness/config/`)
- `HarnessConfig`: Immutable configuration model loaded from YAML/JSON with validation (`load_config(path: str | Path | None) -> HarnessConfig`).
- `RuleConfig`, `GateConfig`, `ReviewConfig`, `CaseConfig`: Typed sub-configurations (including `atomic_io_allowed_paths`, `subprocess_allowed_paths`, `baseline_path`, `ratchet_ceiling`, `enforce_test_contract`, `warn_test_module_lines`).
- `HarnessError`, `ConfigurationError`, `GateViolationError`, `ArchitectureViolationError`: Structured domain exceptions.
- Markdown lexical scan primitives (`harness/foundation/markdown_scan.py`): `ScannedMarkdownLine`, `scan_markdown_document`, `strip_inline_code_spans`, `strip_markdown_html_comments`, and `split_markdown_table_row_raw` shared across L4 and L6.

### L1 Parser & L2 Rules (`harness/ast/`, `harness/rules/`)
- `BaseAstParser`: Abstract parser interface with methods `parse_file(path: Path) -> AstParseResult` and `get_tokens(path: Path) -> list[TokenInfo]`.
- `StandardAstParser(BaseAstParser)`: Zero-dependency standard library implementation.
- `TreeSitterParser(BaseAstParser)`: Tree-sitter adapter with graceful fallback to `StandardAstParser`.
- `ArchitectureRule`: Protocol with `check(context: ProjectContext) -> list[Violation]`.
- `RatchetEngine` / `RatchetBaseline` / `RatchetState`: Fingerprint-based baseline ledger tracking blocking violations against `entry_ceiling` and `ratchet_ceiling`.

### L3 Perception & L4 Adjudication (`harness/perception/`, `harness/adjudication/`)
- `CommandInterceptor`: `intercept(command: str, context: ExecutionContext) -> InterceptResult` (`ALLOW`, `FAST_PATH`, `INTERCEPT_WITH_QUESTION`).
- `QuestionGenerator`: `generate_question(motivation: BadMotivationType, details: dict) -> str`.
- `ReviewContext`: Immutable adjudication input context (including `pr_id`, `task_spec`, `pr_diff`, `modified_files`, `repo_root`, `injected_cases`, `few_shot_prompt`, and `is_draft: bool`).
- `AdjudicationEngine`: `adjudicate(task_spec: str, pr_diff: str, context: ReviewContext) -> AdjudicationReport`.
- `ReviewPromptBundle`: Unified prompt bundle generated by `prompt_bundle.py` for both `square review --emit-prompt` and LLM semantic adjudication.
- `AdjudicationReport`: Contains 4-state `verdict` (`REJECT_REFACTOR`, `HOLD`, `MERGE`, `COMMENT`), `fatal_cause: str`, `blade_evaluations`, `p2_suggestions: tuple[str, ...]`, `markdown_output`, and `prompt_bundle_markdown`.
- Contract validation (`harness/adjudication/contract_validator.py`, `review_validator.py`): `validate_issue_contract`, `validate_pr_contract`, `validate_review_contract`, and `is_lightweight_eligible_paths` returning `ContractValidationResult`.

### L5 Cases & L6 CLI (`harness/cases/`, `harness/cli/`)
- `CaseRegistry`: `add_case(case: AntiPatternCase) -> None`, `list_cases(filter_by: str | None) -> list[AntiPatternCase]`, `export_few_shot_prompt(...)`.
- `cli.main()`: Entry point for `square init`, `square check`, `square baseline`, `square intercept`, `square hook`, `square review` (with `--emit-prompt`, `--draft`, `--max-diff-chars`, and `--pr-id`), `square contract-check` (`--type issue|pr|review`, `--title`, `--mode`, `--diff`, `--changed-file`, `--draft`, `--format`), and `square case`.

## Code Layout
```text
/home/square/
├── harness/
│   ├── __init__.py                # Clean export of public API & version
│   ├── foundation/                # L0: Types, exceptions, atomic IO, Markdown lexical scan
│   │   ├── __init__.py
│   │   ├── exceptions.py          # Domain exception hierarchy (Fail-Fast)
│   │   ├── types.py               # Immutable domain data models
│   │   ├── atomic_io.py           # Atomic file reading/writing primitives
│   │   └── markdown_scan.py       # Shared Markdown lexical scanner (fences, inline code, HTML comments, tables)
│   ├── config/                    # L1: Configuration models & loader (isolated from ast)
│   │   ├── __init__.py
│   │   ├── schema.py              # Configuration schema & defaults
│   │   └── loader.py              # YAML/JSON loader & validator
│   ├── ast/                       # L1: AST dual-engine & repo index (isolated from config)
│   │   ├── __init__.py
│   │   ├── module_classifier.py   # Production vs test module path classifier
│   │   ├── parser_base.py         # Abstract parser interface
│   │   ├── repo_index.py          # Repository AST symbol & import indexer
│   │   ├── standard_parser.py     # Python standard ast + tokenize parser
│   │   └── tree_sitter_adapter.py # Tree-sitter adapter with fallback
│   ├── rules/                     # L2: 13 static architecture & test-contract rules + ratchet
│   │   ├── __init__.py
│   │   ├── context_builder.py     # Project AST context & scan budget builder
│   │   ├── engine.py              # Rule runner & default 13-rule registry
│   │   ├── layering_rule.py       # Monodirectional layering (L1 peer isolation), Tarjan cycles, private symbols
│   │   ├── primitives_rule.py     # Single-entry atomic IO & subprocess enforcement
│   │   ├── budget_rule.py         # Module <= 800 (warn 600), function <= 100 line budgets
│   │   ├── anti_cheat_rule.py     # Semicolons, nested ternaries, single-line compounds, comprehensions
│   │   ├── cleanliness_rule.py    # No junk drawer (utils), pure __init__, non-empty docstring, no mechanical slicing
│   │   ├── fail_fast_rule.py      # No getattr(self, "_...") walling & no silent swallowing
│   │   ├── ratchet.py             # Baseline snapshot & monotonic ratchet engine
│   │   └── test_contract_rule.py  # Test hygiene & equivalence boundary guard
│   ├── perception/                # L3: Dynamic behavior perception & fast-path
│   │   ├── __init__.py
│   │   ├── classifier.py          # Command classifier (hash, full test, duplicate)
│   │   ├── questions.py           # Heuristic questioning generator
│   │   ├── router.py              # Fast-path vs strict-gate router
│   │   ├── shell_lexer.py         # Shared quote-aware shell lexer, splitter, redir & subshell facade
│   │   ├── shell_parser.py        # Command wrapper unwrapper, interpreter extractor & opt-in parser
│   │   └── shell_subshell.py      # Single-pass explicit-stack shell frame scanner, subshell extractor & masker
│   ├── adjudication/              # L4: Unanchored independent review
│   │   ├── __init__.py
│   │   ├── baseline_modeler.py    # Counterfactual baseline modeler & engine
│   │   ├── contract_parser.py     # Issue / PR / Review structured contract parser
│   │   ├── contract_validator.py  # Issue / PR / Review structured contract validator
│   │   ├── diff_inspector.py      # Unified diff AST & scope inspector
│   │   ├── formatter.py           # Inverted pyramid report generator
│   │   ├── llm_client.py          # Optional semantic LLM review client
│   │   ├── location_sanitizer.py  # Repo-relative location, URI & inline text sanitizer
│   │   ├── prompt_bundle.py       # Unified review prompt bundle builder (--emit-prompt)
│   │   ├── repo_audit.py          # Repository-grounded AST auditor
│   │   ├── review_validator.py    # Four-state Review contract structure validator
│   │   └── surgical_blades.py     # 5 surgical blades evaluator
│   ├── cases/                     # L5: Trophy case registry
│   │   ├── __init__.py
│   │   ├── registry.py            # Case storage, retrieval, and persistence
│   │   └── models.py              # AntiPatternCase data model
│   └── cli/                       # L6: CLI dispatcher & hooks
│       ├── __init__.py
│       ├── bootstrap.py           # Idempotent project & portable hook bootstrapper
│       ├── check_runner.py        # check & baseline execution orchestrator
│       ├── contract_runner.py     # contract-check CLI runner & text/JSON formatter
│       ├── entrypoint.py          # Main CLI commands (init, check, baseline, intercept, hook, review, contract-check, case)
│       ├── hook_installer.py      # Idempotent Antigravity, Claude Code & Git pre-commit hook installer
│       ├── hook_session.py        # Cross-process hook session & duplicate check state
│       ├── hooks.py               # Agent lifecycle hook stdin/stdout adapters
│       └── review_runner.py       # review (--emit-prompt / --draft / LLM) & case CLI orchestrator
├── specs/                         # Source contracts (2 resident + 1 stack pack + 3 on-demand)
│   ├── engineering_contract.md    # Resident: universal engineering/testing kernel + 3-layer defense boundary
│   ├── communication_contract.md  # Resident: AI Agent daily peer communication contract
│   ├── packs/
│   │   └── python_cli.md          # Stack pack: Python / CLI / AST boundary examples SSOT
│   ├── issue_contract.md          # On-demand: Issue root cause & tiered reporting contract
│   ├── pr_contract.md             # On-demand: PR tiered change disclosure & evidence contract
│   └── review_contract.md         # On-demand: initial/re-review split, 5 triage criteria & 5 surgical blades review contract
├── tests/
│   ├── test_architecture.py       # Framework self-guarding architecture tests
│   ├── architecture_allowlist.py  # Ratchet baseline registry (ENTRY_CEILING = 0)
│   ├── unit/                      # Modular unit tests
│   └── e2e/                       # Requirement-driven E2E test suite (Tiers 1-5)
└── PROJECT.md                     # Single source of truth project scope & governance decisions
```
