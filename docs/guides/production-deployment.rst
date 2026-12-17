Production Deployment Guide
===========================

Production deployments harden AI workloads with defense in depth:

- **Zero-Trust Sandbox**: Enable ``deploy/helm/product-value-system/values-security-enhanced.yaml``
  for gVisor ``runsc`` isolation, strict Seccomp (``SCMP_ACT_ERRNO``), AppArmor/SELinux MCS,
  IMDS-blocking ``NetworkPolicy``, Istio ``STRICT`` mTLS, and Falco runtime monitoring. Audit
  manifests programmatically via :class:`~product_value_system.sandbox.zero_trust.ZeroTrustSandboxAuditor`.
- **15-SLO Monitoring & Progressive Delivery**: Track availability, latency, quality, and business
  SLOs via :class:`~product_value_system.monitoring.slo_engine.SLOEngine`, control gradual rollouts
  with :class:`~product_value_system.feature_flags.client.FeatureFlagClient`, and review executive
  ROI in Grafana (``monitoring/grafana/dashboards/outcomes_roi.json``).
- **OWASP LLM Top 10 (10/10)**: Enforce unified pre/post request protection via
  :class:`~product_value_system.security.owasp_complete.OWASPCompleteController`.

See :doc:`../api/security`, :doc:`../api/observability`, and :doc:`../api/deployment`.
