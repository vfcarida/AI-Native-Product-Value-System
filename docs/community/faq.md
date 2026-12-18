# Community Frequently Asked Questions (FAQ)

## General & Licensing

**Q: What license does AI-Native Product Value System use?**  
A: [Apache License 2.0](../../LICENSE), permitting commercial and academic use with attribution and patent grant protections.

**Q: Do I need paid LLM API keys to run or contribute to the repository?**  
A: No. The entire local test suite, `pvs-diagnose`, `pvs-repl`, Sphinx docs, complexity checks, and platform demos run offline at **\$0.00 external API cost** using `MockModelAdapter`.

## Contributing & Onboarding

**Q: How fast can I set up a local development environment?**  
A: Run `./scripts/setup_dev_env.sh` (or the PowerShell equivalent in [Developer Environment Setup](../onboarding/dev_environment_setup.md)) and verify with `python scripts/validate_dev_env.py`.

**Q: Do contributors have to sign a CLA?**  
A: No. Contributions are accepted directly under the repository's Apache 2.0 license (inbound = outbound).

**Q: Why did CI fail on cyclomatic complexity?**  
A: All newly added or modified functions in a PR must have McCabe Cyclomatic Complexity `<= 15`. See the [Refactoring Playbook](../metrics/refactoring_playbook.md) for fast Extract Method and Guard Clause patterns.

## Academic Citation

**Q: How do I cite this software in a paper or technical report?**  
A: Click **"Cite this repository"** on GitHub (powered by [CITATION.cff](../../CITATION.cff)) or copy the BibTeX/APA/MLA entries from the [README Citation section](../../README.md#citation).

Back to [Community Hub](index.md).
