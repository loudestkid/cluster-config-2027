---
name: major-upgrade-investigator
description: >-
  Investigates and safely applies Renovate-suggested major chart upgrades for TrueCharts and Flux.
  Use when given a Renovate upgrade string (e.g. "chore(flux): update image <chart> <old> → <new>")
  or when planning major version upgrades to inspect upstream git diffs, schema changes, and validate rendering before applying.
---

# Major Upgrade Investigator Skill

This skill guides the inspection, schema validation, and application of major chart version upgrades recommended by Mend Renovate for this repository (`cluster-config-2027`).

---

## When to Activate

Activate this skill when:
- The user provides a Renovate commit message or PR title (e.g. `chore(flux): update image blocky 25.0.0 → 26.0.0`).
- The user asks whether a major version upgrade for a chart is safe to apply.
- An upgrade failed and needs investigation against upstream chart commits and schemas.

---

## The Investigation Workflow

When given an upgrade string (e.g. `chore(flux): update image <chart> <old> → <new>`):

### Step 0: Ensure Secrets Are Decrypted (Prerequisite)
The investigation script renders Helm templates against local values, which require real cluster substitutions from `kubernetes/config/cluster-secrets.sops.yaml`.
- The script enforces that `kubernetes/config/cluster-secrets.sops.yaml` is decrypted.
- If encrypted with SOPS, prompt the user (or run):
  ```bash
  ./clustertool decrypt
  ```
- Remember to always re-encrypt (`./clustertool encrypt`) before committing!

### Step 1: Run the Automated Investigation Tool
Execute the built-in investigation script:
```bash
./scripts/investigate-upgrade.py "chore(flux): update image <chart> <old> → <new>"
```

This automated script performs:
1. **Upstream Chart Inspection in `/home/andrew/code/truecharts-org/truecharts`:**
   - Finds the commit range between `<old>` and `<new>`.
   - Diffs `Chart.yaml` and `values.yaml` and summarizes upstream git commit logs.
2. **Local Deployment Matching:**
   - Finds the matching `helm-release.yaml` in `kubernetes/apps/**/helm-release.yaml`.
3. **Strict Schema Validation:**
   - Validates the current manifest's `spec.values` against the new version's JSON schema using `./scripts/validate-schemas.py`.
4. **Helm Template Verification:**
   - Pulls the new chart from `oci://oci.trueforge.org/truecharts/<chart>:<new>` into a temporary directory.
   - Executes `helm template` with `--kube-version 1.37.0` and Gateway API / Envoy / Barman Cloud API versions (`barmancloud.cnpg.io/v1/ObjectStore`, `gateway.networking.k8s.io/v1/HTTPRoute`, `gateway.envoyproxy.io/v1alpha1/SecurityPolicy`).

---

### Step 2: Analyze Risk & Breaking Patterns

Check for known breaking change patterns in TrueCharts Common-2026 (`32.x+`) upgrades:
1. **Strict Closed Schema (`additionalProperties: false`):** Unknown or removed keys fail rendering.
2. **Secret Env Vars (`secret.env-secrets.data`):** Many charts move sensitive env vars to `secret.env-secrets` — check upstream `values.yaml` diffs.
3. **Gateway API / Envoy (`route.main`):** Verify `integrations.envoy.auth` and `ReferenceGrant` compatibility.
4. **CNPG (`dependencies.postgresql`):** Check `pgVersion` defaults, `plugin-barman-cloud` `ObjectStore` compatibility, and immutable `Backup` specs.
5. **Upstream Application Binary Jump:** Review if `appVersion` changed and has app-level breaking changes or migrations.

---

### Step 3: Present Findings & Apply

Present a concise summary (`appVersion`, library changes, schema/template status, breaking changes, and `SAFE TO UPGRADE` vs `MANUAL ADJUSTMENT REQUIRED`).

If safe to apply:
1. Apply the version bump and schema header:
   ```bash
   ./scripts/investigate-upgrade.py "chore(flux): update image <chart> <old> → <new>" --apply
   ```
2. Re-encrypt secrets (`./clustertool encrypt`) and re-validate (`./scripts/validate-schemas.py <manifest-path>`).
3. Commit and push to `main`.
