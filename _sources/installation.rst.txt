Installation Guide
==================

Requirements
------------

- **Python**: 3.12 or 3.13
- **Operating Systems**: Linux, macOS, or Windows
- **Optional Infrastructure**: PostgreSQL 14+ (with ``pgvector``), Redis 7+, Temporal.io,
  Docker / Kubernetes (gVisor + Falco) for production deployments

Standard Editable Install
-------------------------

.. code-block:: bash

   pip install -e .

Optional Feature Extras
-----------------------

Install only the capability bundles you need:

.. code-block:: bash

   # Developer & test tooling
   pip install -e ".[dev]"

   # Sphinx API documentation & interrogate coverage
   pip install -e ".[docs]"

   # LLM provider SDKs
   pip install -e ".[anthropic,bedrock]"

   # Security ML (Presidio + spaCy), caching, and intelligent routing
   pip install -e ".[security-ml,caching,routing]"

   # Complete platform bundle
   pip install -e ".[all]"

Building Documentation Locally
------------------------------

.. code-block:: bash

   cd docs
   sphinx-build -b html . _build/html

Open ``docs/_build/html/index.html`` in your browser to explore the searchable documentation
portal.
