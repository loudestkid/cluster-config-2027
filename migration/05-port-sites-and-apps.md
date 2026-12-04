# Session 5: Port Sites & Utility Apps (`recipes`, `wedding`, `filebrowser`) & Repo Finalization

## Objective
Port the remaining 3 custom apps (`recipes`, `wedding`, `filebrowser` — `truenas-access` is intentionally dropped) to clean **Common-2026 (`32.x`) + Envoy Gateway** manifests, generate all missing Kustomizations (`clustertool genks`), generate Talos configs (`clustertool genconfig`), encrypt secrets (`clustertool encrypt`), validate the entire repository, and push `cluster-config-2027` to GitHub.

---

## Prerequisites
- Sessions 1–4 complete.

---

## Step 1: Check Latest Common-2026 Chart Versions

Inspect `Chart.yaml` and `values.yaml` in `/home/andrew/code/truecharts-org/truecharts/charts/` for:
- `grav` (used by `recipes` and `wedding`)
- `filebrowser`

---

## Step 2: Port `recipes` & `wedding` (`kubernetes/apps/sites/`)

Both releases share the `sites` namespace. Reference `truecharts-config-2025/clusters/main/kubernetes/sites/{recipes,wedding}/helm-release.yaml`:

1. **`recipes`** (`kubernetes/apps/sites/recipes/app/`):
   - Chart: `grav` (latest Common-2026 version).
   - Route: External Envoy Gateway (`${RECIPES_DNS_PREFIX}${DOMAIN_0}`), **no** Authelia forward-auth (public site).
   - VolSync: `config` PVC, restic name **`recipes-config-2025`**, `dest.enabled: true`, `src.enabled: true`.
2. **`wedding`** (`kubernetes/apps/sites/wedding/app/`):
   - Chart: `grav` (latest Common-2026 version).
   - Route: External Envoy Gateway (`${WEDDING_DNS_PREFIX}${DOMAIN_0}`), **no** Authelia forward-auth (public site).
   - Persistence: `media` NFS `${TRUENAS_IP}:${SITES_MEDIA_PATH}` at `/media`; `config` PVC with restic name **`wedding-config-2025`** (`dest.enabled: true`, `src.enabled: true`).
3. **Shared Namespace Note:** Ensure `namespace.yaml` (`name: sites`) is defined once cleanly (not conflicting across `recipes` and `wedding` kustomizations) and verify how `clustertool genks` scaffolds `kubernetes/apps/sites/`.

---

## Step 3: Port `filebrowser` (`kubernetes/apps/other/filebrowser/`)

- Reference `truecharts-config-2025/clusters/main/kubernetes/apps/filebrowser/helm-release.yaml`.
- Service: Keep `ClusterIP` (port `10187`).
- Route: External Envoy Gateway (`${FILES_DNS_PREFIX}${DOMAIN_0}`) + Authelia forward-auth (`authelia.authelia.svc.cluster.local:9091`).
- Persistence & VolSync (**2 VolSync PVCs!**):
  - `config` (`/config`): restic name **`filebrowser-config`**, `dest.enabled: true`, `src.enabled: true`.
  - `database` (`/database`): restic name **`filebrowser-database`**, `dest.enabled: true`, `src.enabled: true`.
  - `data` (`/data`): NFS `${TRUENAS_IP}:${MEDIA_PATH}`, `autoPermissions.enabled: false`.
- Prune legacy boilerplate (`release_name`, `resources: {}`, redundant probes/env already set by chart defaults).

---

## Step 4: Validate Schemas & Offline Helm Template Render

Run `./scripts/validate-schemas.py` across the **entire** `kubernetes/apps/` tree and run offline `helm template --kube-version 1.37.0` for `recipes`, `wedding`, and `filebrowser`.

---

## Step 5: Generate Kustomizations, Talos Configs, Encrypt & Push

1. Generate missing `ks.yaml` and `kustomization.yaml` files:
   ```bash
   cd /home/andrew/code/cluster-config-2027
   ./clustertool genks
   ```
2. **Carefully review every generated `ks.yaml` and `kustomization.yaml`**, especially:
   - `kubernetes/apps/networking/` (`authelia` includes `reference-grant.yaml`; `lldap`; `cloudflared`)
   - `kubernetes/apps/media/` (shared namespace `media` for `plex` vs individual namespaces for `qbt`, `jackett`, `sonarr`, `radarr`, `kavita`)
   - `kubernetes/apps/sites/` (shared namespace `sites` for `recipes` and `wedding`)
   - `kubernetes/apps/other/` (`filebrowser`)
   - `kubernetes/apps/system/generic-device-plugin/` (if ported)
   - Ensure `dependsOn` ordering makes sense if needed (e.g., `cluster-secrets` / `volsync` / `cloudnative-pg` / `envoy-gateway`).
3. Run `kustomize build` (or `kubectl kustomize`) on `kubernetes/apps/` subdirectories to verify zero Kustomize syntax/path errors.
4. Generate Talos configs and encrypt all SOPS secrets:
   ```bash
   ./clustertool genconfig
   ./clustertool encrypt
   ```
5. Verify no plaintext secrets are staged (`git status`, `git diff --cached`), then commit and push to `main`:
   ```bash
   git add -A
   git commit -m "feat: initial ClusterTool 5.0.0 & Common-2026 cluster configuration"
   git push origin main
   ```

---

## Exit Criteria
- [ ] `recipes`, `wedding`, and `filebrowser` authored cleanly for Common-2026 + Envoy Gateway.
- [ ] All custom HelmReleases pass schema validation and offline `helm template` rendering.
- [ ] `./clustertool genks`, `./clustertool genconfig`, and `./clustertool encrypt` all succeeded with zero errors.
- [ ] `cluster-config-2027` is committed and pushed to `origin/main` (required before Flux can sync during Session 6 bootstrap).
- [ ] Mark Session 5 complete in [`README.md`](./README.md).
