"""Runtime configuration for the SecurePayment sandbox.

HW4-vulnerable: the settlement-API credential is hard-coded and committed to
source control. Anyone with read access to the repository (or its history) can
read it, so the secret must be treated as compromised the moment it lands here.
"""

# Credential for the simulated acquirer settlement API.
# FIXME(hw4): move this out of the repository before launch.
ACQUIRER_API_KEY = "sk_live_QAKZmf4z5q9Y9GMAZRpTAi4zmLECNK"
