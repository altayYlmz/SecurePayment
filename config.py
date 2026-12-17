"""Runtime configuration for the SecurePayment sandbox.

Secrets are injected from the environment (a secret manager in production, GitHub
Actions encrypted secrets in CI), never committed to source control. The previous
hard-coded acquirer key was rotated and revoked; this module only reads the
current value from the environment.
"""
import os

# Credential for the simulated acquirer settlement API, supplied at deploy time.
# Absent in the local sandbox, in which case settlement runs offline.
ACQUIRER_API_KEY = os.environ.get("ACQUIRER_API_KEY", "")
