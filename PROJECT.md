# Project: Constraint Engineering Harness Framework

## Architecture
A malleable Harness framework for AI Coding Agents to reshape model behavior motivation via cognitive scaffolding, AST architecture gates, unanchored independent adjudication, and strict dogfooding.

### System Layering (Unidirectional, Strict L0 ~ L6)
- **L0: Foundation & Config (`harness/foundation/`, `harness/config/`)**: Core domain types, immutable models, atomic file operations, fail-fast exception hierarchy, YAML/JSON configuration loading & schema validation. Zero external dependencies.
- **L1: Syntax & AST Parsing (`harness/ast/`)**: Dual-engine parser adapter (`StandardAstParser` based on Python `ast` + `tokenize`, and `TreeSitterParser` optional plugin), token stream analyzers, and code structure extractors.
- **L2: Architecture Guards & Ratchet (`harness/rules/`)**: Architecture rules engine (layering, cycle detection via Tarjan, private symbol bounds, primitives single entry, module/function size budgets, junk drawer `utils` ban, pure `__init__.py` export, defensive `getattr` ban, ratchet allowlist mechanism, and anti-cheating compression detector).
- **L3: Dynamic Perception & Interception (`harness/perception/`)**: Runtime command classifier, purposeless self-check detector (hash checks, unconstrained test runs, duplicate checks), heuristic question generator, and smart tiered routing (Fast-Path vs Strict-Gate).
- **L4: Unanchored Independent Adjudication (`harness/adjudication/`)**: Unanchored independent modeling engine (Counterfactual Baseline), 5 surgical blades evaluator (root cause, abstraction granularity, evolution thoroughness, complexity ROI, independent verification), and inverted pyramid review formatter.
- **L5: Case Registry & Knowledge Base (`harness/cases/`)**: Anti-pattern case database, trophy registry CLI/API ("战绩沉淀入库"), persistent JSONL store, and Few-Shot guidance injection.
- **L6: CLI & Agent Lifecycle Hooks (`harness/cli/`)**: Command-line interface dispatcher, agent hook adapters (Claude Code, Codex, Antigravity), formatting and report generators.

## Feature Inventory
Every feature from the Survey phase is mapped to its assigned milestone.
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| 1 | Core Rigor Criterion | Engineering rigor depends solely on essence, run, and evidence — not check count or defense thickness | M1 | `AGENTS.md` §35-36 |
| 2 | Domain Ontology & Abstraction | Concept attribution three questions; upward abstraction; ban on trigger-sample hardcoded branches | M1 | `AGENTS.md` §1 |
| 3 | Value Closure & Evolution | Build-and-use integration; single factual source (SSOT); primary/secondary distinction; no legacy dual-track | M1 | `AGENTS.md` §2, §7 |
| 4 | First-Principles & Stop-Loss | Human intuition & physics commonsense; 1-round blocked stop-loss circuit breaker | M1 | `AGENTS.md` §3 |
| 5 | Minimal Verification & Answer-and-Stop | 4-element admission; single-point verification answers and stops; no unprompted final sweep | M1 | `AGENTS.md` §4 |
| 6 | Single Responsibility & High Cohesion | Module docstring responsibility declaration; ban `utils/helpers/common/misc` & `__init__.py` implementation | M1 | `AGENTS.md` §5 |
| 7 | Explicit Assumptions & Continuous Advance | Pre-align scope; advance under authorization; counter sycophancy with candid pushback | M1 | `AGENTS.md` §6 |
| 8 | Minimal Implementation & Fail-Fast | YAGNI; validate only at external boundary; internal fail-fast; ban `getattr` walling & silent swallowing | M1 | `AGENTS.md` §8 |
| 9 | Genuine Business Closure & Anti-Complicity | Independent semantic test derivation; ban poison tests; verify trigger and sibling scenarios | M1 | `AGENTS.md` §10 |
| 10 | Workflow Contracts & Specs | Issue root cause lock, PR honest disclosure & evidence contract, Review unanchored adjudication, Test & Communication contracts | M1 | `specs/*_contract.md` |
| 11 | Static AST Architecture Guards | 13 architecture rules: layering, cycles, private symbols, primitives, budgets, junk ban, pure `__init__`, ratchet | M2 | `test_architecture.py` |
| 12 | Dual-Engine Parser & Anti-Cheating | Tree-sitter adapter + standard ast fallback; detect semicolon chaining, nested ternaries, single-line compounds | M2 | R2.1, survey_ast |
| 13 | Dynamic Perception & Heuristic Questions | Intercept purposeless hash checks, unconstrained test runs, duplicate checks; emit reflective questions | M2 | R2.2 |
| 14 | Intelligent Tiered Routing | Fast-path for docs/formatting/config (<10ms) vs strict-gate for Python logic & public contracts | M2 | R2.3 |
| 15 | CLI & Agent Hooks Integration | CLI command dispatch, agent lifecycle hooks (Codex, Claude Code, Antigravity) | M3 | R2, survey_ast |
| 16 | Unanchored Independent Adjudication | Counterfactual baseline modeling, 5 surgical blades, inverted pyramid output (verdict + fatal cause in top 3 lines) | M3 | R3.1, `specs/review_contract.md` |
| 17 | Project-Specific Malleable Configuration | YAML/JSON configuration schema for rules, threshold sensitivities, custom anti-patterns | M1 | R3.2 |
| 18 | Anti-Pattern Trophy Case Logging Tool | Case registration CLI/API ("战绩沉淀入库") syncing to persistent JSONL registry | M3 | R3.3 |
| 19 | Framework Dogfooding Architecture | Strict L0~L6 layering, zero utils, docstring responsibility, module <= 800, function <= 100, own `test_architecture.py` | M4 | R4 |
| 20 | End-to-End Rehearsal Scenario | Simulated bad-motivation agent guided to high-quality code through interception and adjudication | M4 | AC E2E |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | Cognitive Base & Project Configuration | Cognitive scaffolding, motivation-to-rule specs, workflow contracts, L0 foundation models, and YAML/JSON malleable configuration schema (Features 1-10, 17) | none | DONE |
| M2 | AST Architecture Guards & Dynamic Gate Engine | Dual-engine AST parser (standard ast + tree-sitter adapter), anti-cheating compression detector, 13 architecture & ratchet rules, dynamic command interception & heuristic questioning, fast-path/strict-gate router (Features 11-14) | M1 | DONE |
| M3 | Unanchored Adjudication, Trophy Logging & CLI Hooks | Counterfactual baseline modeling, 5 surgical blades review, inverted pyramid report formatter, trophy case registry CLI/tool ("战绩入库"), and agent hooks integration (Features 15, 16, 18) | M1, M2 | DONE |
| M4 | Dogfooding Architecture Compliance & E2E Rehearsal | Self-guarding `test_architecture.py`, E2E rehearsal scenario simulation, 100% pass of E2E test suite, and Tier 5 adversarial coverage hardening (Features 19, 20) | M1, M2, M3, TEST_READY | DONE |
| E2E | Opaque-Box E2E Testing Track | Independent requirement-driven test infrastructure and Tiers 1-4 comprehensive test suite across all 20 features | none (parallel) | DONE |

## Interface Contracts

### M1 Foundation & Config (`harness/config/`, `harness/foundation/`)
- `HarnessConfig`: Immutable configuration model loaded from YAML/JSON with validation (`load_config(path: str | Path | None) -> HarnessConfig`).
- `RuleConfig`, `GateConfig`, `ReviewConfig`, `CaseConfig`: Typed sub-configurations.
- `HarnessError`, `ConfigurationError`, `GateViolationError`: Structured domain exceptions.

### M1 ↔ M2 Parser & Rules (`harness/ast/`, `harness/rules/`)
- `BaseAstParser`: Abstract parser interface with methods `parse_file(path: Path) -> AstParseResult` and `get_tokens(path: Path) -> list[TokenInfo]`.
- `StandardAstParser(BaseAstParser)`: Zero-dependency standard library implementation.
- `TreeSitterParser(BaseAstParser)`: Tree-sitter adapter with graceful fallback to `StandardAstParser`.
- `ArchitectureRule`: Protocol with `check(context: ProjectContext) -> list[Violation]`.
- `RatchetState`: State container tracking current violations vs allowed baselines (`ENTRY_CEILING`).

### M2 ↔ M3 Perception & Adjudication (`harness/perception/`, `harness/adjudication/`)
- `CommandInterceptor`: `intercept(command: str, context: ExecutionContext) -> InterceptResult` (`ALLOW`, `FAST_PATH`, `INTERCEPT_WITH_QUESTION`).
- `QuestionGenerator`: `generate_question(motivation: BadMotivationType, details: dict) -> str`.
- `AdjudicationEngine`: `adjudicate(task_spec: str, pr_diff: str, context: ReviewContext) -> AdjudicationReport`.
- `AdjudicationReport`: Contains `verdict` (REJECT_REFACTOR, HOLD, MERGE), `fatal_cause: str`, `blade_evaluations: list[BladeResult]`, `markdown_output: str`.

### M3 ↔ M5 Cases & CLI (`harness/cases/`, `harness/cli/`)
- `CaseRegistry`: `add_case(case: AntiPatternCase) -> None`, `list_cases(filter_by: str | None) -> list[AntiPatternCase]`.
- `cli.main()`: Entry point for `harness check`, `harness intercept`, `harness review`, `harness case add`.

## Code Layout
```
/home/square/
├── harness/
│   ├── __init__.py                # Clean export of public API & version
│   ├── foundation/                # L0: Types, exceptions, atomic IO
│   │   ├── __init__.py
│   │   ├── exceptions.py          # Domain exception hierarchy (Fail-Fast)
│   │   ├── types.py               # Immutable domain data models
│   │   └── atomic_io.py           # Atomic file reading/writing primitives
│   ├── config/                    # L1: Configuration models & loader
│   │   ├── __init__.py
│   │   ├── schema.py              # Configuration schema & defaults
│   │   └── loader.py              # YAML/JSON loader & validator
│   ├── ast/                       # L1: AST dual-engine & token analysis
│   │   ├── __init__.py
│   │   ├── parser_base.py         # Abstract parser interface
│   │   ├── standard_parser.py     # Python standard ast + tokenize parser
│   │   └── tree_sitter_adapter.py # Tree-sitter adapter with fallback
│   ├── rules/                     # L2: Static architecture & anti-cheating rules
│   │   ├── __init__.py
│   │   ├── engine.py              # Rule runner & registry
│   │   ├── layering_rule.py       # Monodirectional layering & Tarjan cycles
│   │   ├── budget_rule.py         # Module <= 800, function <= 100 line budgets
│   │   ├── anti_cheat_rule.py     # Semicolons, nested ternaries, single-line compounds
│   │   ├── cleanliness_rule.py    # No junk drawer (utils), pure __init__, docstring check
│   │   ├── fail_fast_rule.py      # No getattr(self, "_...") defensive walling
│   │   ├── ratchet.py             # Baseline lock & ratchet ledger
│   │   └── test_contract_rule.py  # Test hygiene & equivalence boundary guard
│   ├── perception/                # L3: Dynamic behavior perception & fast-path
│   │   ├── __init__.py
│   │   ├── classifier.py          # Command classifier (hash, full test, duplicate)
│   │   ├── questions.py           # Heuristic questioning generator
│   │   └── router.py              # Fast-path vs strict-gate router
│   ├── adjudication/              # L4: Unanchored independent review
│   │   ├── __init__.py
│   │   ├── baseline_modeler.py    # Counterfactual baseline modeler
│   │   ├── contract_parser.py     # Issue / PR / Review structured contract parser
│   │   ├── diff_inspector.py      # Unified diff AST & scope inspector
│   │   ├── surgical_blades.py     # 5 surgical blades evaluator
│   │   └── formatter.py           # Inverted pyramid report generator
│   ├── cases/                     # L5: Trophy case registry
│   │   ├── __init__.py
│   │   ├── registry.py            # Case storage, retrieval, and persistence
│   │   └── models.py              # AntiPatternCase data model
│   └── cli/                       # L6: CLI dispatcher & hooks
│       ├── __init__.py
│       ├── bootstrap.py           # Idempotent project & agent guidance bootstrapper
│       ├── entrypoint.py          # Main CLI commands (init, check, intercept, review, case)
│       └── hooks.py               # Agent hooks integration wrappers
├── specs/                         # Cognitive specifications & engineering contracts
│   ├── cognitive_scaffolding.md   # Motivation-to-rules complete mapping
│   ├── communication_contract.md  # Clear expression, honest boundary & anti-sycophancy contract
│   ├── issue_contract.md          # Issue root cause & scope lock contract
│   ├── pr_contract.md             # PR honest disclosure & evidence contract
│   ├── review_contract.md         # Unanchored review & 5 blades contract
│   └── test_contract.md           # Equivalence saturation & test hygiene contract
├── tests/
│   ├── test_architecture.py       # Framework self-guarding architecture tests
│   ├── architecture_allowlist.py  # Ratchet baseline registry (ENTRY_CEILING = 0)
│   ├── unit/                      # Modular unit tests
│   └── e2e/                       # Requirement-driven E2E test suite (Tiers 1-4)
├── PROJECT.md                     # Single source of truth project scope
└── TEST_READY.md                  # Published by E2E Testing track when ready
```
