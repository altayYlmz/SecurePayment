# HW4 — Leaked secret and the CI security pipeline

## 1. Vulnerable feature

SecurePayment settles paid orders through a simulated **acquirer settlement API**,
which needs a bearer credential. At tag `hw4-vulnerable` that credential is
hard-coded in a tracked file and read by the running server:

- `config.py` — `ACQUIRER_API_KEY = "sk_live_QAKZ…"` (a real, usable-looking key
  committed to source control).
- `app.py` — imports `config`, and `acquirer_authorization()` builds the
  `Authorization: Bearer <key>` header; `serve` reports settlement readiness from
  it at startup.

Anyone who can read the repository — or just its git history — obtains the key.
The CI pipeline added in `.github/workflows/security.yml` (SAST, secret scanning,
dependency audit, and the HW1–HW4 tests) is what surfaces the leak.

## 2. Attacker

The attacker is anyone who gains read access to the repository or a copy of it:
an added collaborator, a contractor, a leaked laptop or backup, a fork, or an
accidentally public mirror. Connecting to our threat model, the acquirer key is a
server-side secret that authenticates SecurePayment to the payment back-end; the
attacker wants it in order to impersonate the service and move money. Secrets in
version control are a classic supply-chain exposure: once committed, a secret is
compromised for every past and future reader of that commit.

## 3. Exploit

The committed key is directly readable, and the pipeline detects it three ways.

1. **gitleaks** flags it by its provider pattern:

   ```
   RuleID:  stripe-access-token
   File:    config.py
   leaks found: 1
   ```

2. **Semgrep** (`p/secrets`) reports `detected-stripe-api-key` on the same line.
3. The automated test asserts the safe state and fails while the key is present.

Run the exploit test from the repository root:

```powershell
python -m unittest discover -v -s tests/security -p "hw4_*.py"
```

Expected (safe): no provider secret in tracked source, the key resolved from the
environment. Actual at `hw4-vulnerable`: the `sk_live_…` literal is found in
`config.py`, so `test_no_provider_secret_in_tracked_source` and
`test_config_has_no_hardcoded_credential` fail — and the whole CI pipeline is red.

## 4. Impact

Possession of the settlement credential lets an attacker call the acquirer API as
SecurePayment: trigger or redirect settlements, read back-end data, and move
money on the shared payment rail. Because the value lives in git history, every
clone and every past commit keeps the secret even after the file is edited, so
the exposure is durable until the key is rotated.

**Rating: High.** A leaked production-style payment credential is a direct path to
financial fraud and service impersonation. In this coursework the key is
synthetic and the acquirer is simulated, so no real money or real credential is
involved, but the class of defect is treated as High.

## 5. Fix

See the diff between `hw4-vulnerable` and `hw4-fixed`. The root-cause fix is to
stop storing the secret in the repository and to rotate the exposed value; the
pipeline is defence in depth that keeps it from recurring.

1. **Rotate (the exposed value is dead).** The leaked `sk_live_QAKZ…` key is
   revoked at the acquirer and a fresh key is issued. Rotation is mandatory
   because git history still contains the old value — removing the line is not
   enough on its own.
2. **Move the secret out of source control.** `config.py` now reads
   `ACQUIRER_API_KEY = os.environ.get("ACQUIRER_API_KEY", "")`. The new key is
   injected at deploy time from the environment / a secret manager (and, for CI,
   from GitHub Actions encrypted secrets). No credential value remains in the
   tree, so the sandbox runs offline when the variable is unset.
3. **CI security pipeline (prevents recurrence).** `.github/workflows/security.yml`
   now runs, on every push and pull request:
   - **SAST** — Semgrep `p/secrets` + `p/python`, failing the build on findings.
   - **Secret scanning** — gitleaks scans the working tree and exits non-zero on
     any leak.
   - **Dependency audit** — pip-audit against `requirements.txt` (the app has no
     third-party Python dependencies; Node uses only built-in crypto).
   - **Security tests** — the HW1–HW4 regression suites, including the HW4
     secret-scan test.

Layers 1–2 fix and neutralise this leak; layer 3 blocks the next one before it
can merge.

## 6. Verification

Test: `tests/security/hw4_secret_scan.py`. Pattern: it asserts the **safe** state,
so it **fails on `hw4-vulnerable`** and **passes on `hw4-fixed`**.

- `test_no_provider_secret_in_tracked_source` scans every tracked code/config file
  (via `git ls-files`) for a provider token and asserts none remain.
- `test_config_has_no_hardcoded_credential` asserts `config.py` holds no secret
  literal and sources the key from the environment.
- `test_acquirer_key_resolves_from_environment` sets `ACQUIRER_API_KEY`, reloads
  `config`, and confirms the value comes from the environment.

Independently, the pipeline's gitleaks and Semgrep jobs fail on `hw4-vulnerable`
(leak present) and pass on `hw4-fixed` (leak removed). Because the vulnerable
revision deliberately fails these gates, **CI is red at `hw4-vulnerable` by design
and green at `hw4-fixed`**.

CI: [Security checks workflow](https://github.com/altayYlmz/SecurePayment/actions/workflows/security.yml)
(the green run is the one for the `hw4-fixed` commit).

## 7. Residual risk

The old value remains in git history at `hw4-vulnerable`; rotation is what makes
that harmless, so the revoked key must never be reinstated. The gitleaks job scans
the working tree, so a secret added and removed within one unpushed branch could
slip a history-only scan — a scheduled full-history scan and a pre-commit gitleaks
hook would close that gap. A secret manager with short-lived, automatically
rotated credentials would reduce the blast radius further. The pipeline's rule
sets also need periodic updates to keep catching new secret formats.

## 8. Contribution

The registered pair is Mehmet Altay Yılmaz and Serhat Er. The HW4 work covers the
leaked-secret scenario, the CI security pipeline (SAST, secret scanning,
dependency audit and the HW1–HW4 tests), the rotation-and-environment fix, the
automated test and this write-up. Individual responsibilities for this revision
have not been separately confirmed.
