# Deep Research From Scratch - Repository Guide

## Repository Structure

This repository builds a comprehensive deep research system from scratch using LangGraph, progressing through 5 tutorial notebooks that demonstrate different components and patterns.

```
deep_research_from_scratch/
├── notebooks/              # Historical tutorials (do not re-run %%writefile)
│   ├── 1_scoping.ipynb     # User clarification and brief generation
│   ├── 2_research_agent.ipynb       # Research agent with custom tools
│   ├── 3_research_agent_mcp.ipynb   # Research agent with MCP servers
│   ├── 4_research_supervisor.ipynb  # Multi-agent supervisor coordination
│   ├── 5_full_agent.ipynb  # Complete end-to-end system
│   └── utils.py            # Shared utilities for notebooks
├── src/deep_research_from_scratch/  # Maintained source (edit here)
│   ├── multi_agent_supervisor.py
│   ├── prompts.py
│   ├── research_agent.py
│   ├── research_agent_mcp.py
│   ├── state_*.py
│   └── utils.py
└── README.md              # Comprehensive documentation
```

## 🚨 Important Development Workflow

**`src/deep_research_from_scratch/` is now the maintained source of truth.** The
notebooks in `notebooks/` are historical tutorials. Their `%%writefile` cells
predate the evidence/citation pipeline and would OVERWRITE the current modules:
do not re-run `%%writefile` cells. Edit `src/` directly and keep `tests/` green.

- Run tests: `uv run pytest`
- Lint/type-check: `uv run ruff check src tests evals` and `uv run mypy src --ignore-missing-imports`
- Offline evaluation (fixtures, not research): `uv run python evals/run_eval.py --mode offline`

## System Architecture

The system implements a three-phase deep research workflow:

1. **Scope** (Notebook 1): Clarify research scope and generate structured briefs
2. **Research** (Notebooks 2-4): Perform research using various agent patterns
3. **Write** (Notebook 5): Synthesize findings into comprehensive reports

### Key Components

- **Scoping Agent**: Clarifies user intent and generates research briefs
- **Research Agent**: Iterative research with custom tools or MCP servers
- **Supervisor Agent**: Coordinates multiple research agents for complex topics
- **Full System**: Integrates all components into end-to-end workflow

## Quick Start for Development

1. Edit modules in `src/deep_research_from_scratch/`
2. Add or update tests in `tests/`
3. Run `uv run pytest` and ruff before committing

## Code Quality and Formatting

### Ruff Formatting Checks

To maintain consistent code formatting across the generated source files, run ruff periodically:

```bash
# Check for formatting issues
ruff check src/

# Auto-fix formatting issues where possible
ruff check src/ --fix

# Check specific file
ruff check src/deep_research_from_scratch/research_agent.py
```

Fix formatting issues directly in `src/`.

**Common formatting fixes needed:**
- **D212**: Ensure docstring summaries start on the same line as triple quotes
- **I001**: Organize imports properly (standard library → third party → local imports)
- **F401**: Remove unused imports
- **D415**: Add periods to docstring summaries