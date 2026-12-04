# Session 3: Port Core Networking & Auth (`authelia`, `lldap`, `cloudflared`)

## Objective
Generate clean, schema-valid **Common-2026 (`32.x`)** manifests for `authelia`, `lldap`, and `cloudflared` under `kubernetes/apps/networking/`, migrating from `ingress-nginx` to **Envoy Gateway** (including the cross-namespace `ReferenceGrant` for Authelia forward-auth) and configuring CNPG **PostgreSQL 16 recovery mode** via `dependencies.postgresql` + `plugin-barman-cloud`.

---

## Prerequisites
- Session 1 complete (exact live CNPG backup `revision` numbers recorded for `authelia` and `lldap`).
- Session 2 complete (exact Envoy Gateway `gateway` / `gatewayNamespace` names recorded in `02-cluster-init-and-talos.md`).

---

## Step 1: Sync Upstream TrueCharts Catalog & Look Up Latest Common-2026 Chart Versions

Update the local TrueCharts catalog clone so we can inspect the exact Common-2026 chart `values.yaml` and latest versions:

```bash
git -C /home/andrew/code/truecharts-org/truecharts fetch upstream
git -C /home/andrew/code/truecharts-org/truecharts checkout master
git -C /home/andrew/code/truecharts-org/truecharts merge --ff-only upstream/master
```

Check the latest `Chart.yaml` versions and `values.yaml` defaults for:
- `charts/stable/authelia/Chart.yaml` & `values.yaml`
- `charts/stable/lldap/Chart.yaml` & `values.yaml`
- `charts/stable/cloudflared/Chart.yaml` & `values.yaml`

Also note the latest Common library schema version in `charts/library/common/Chart.yaml` (for the `# yaml-language-server: $schema=...` header).

---

## Step 2: Port `authelia` (`kubernetes/apps/networking/authelia/`)

Create `kubernetes/apps/networking/authelia/app/` with:
- `namespace.yaml` (`name: authelia`)
- `helm-release.yaml`
- `reference-grant.yaml` (see below)
- `kustomization.yaml` (referencing `namespace.yaml`, `helm-release.yaml`, `reference-grant.yaml`)

### Key Configuration Adaptations for `authelia/app/helm-release.yaml`
Reference `truecharts-config-2025/clusters/main/kubernetes/networking/authelia/helm-release.yaml` and adapt:
1. **Chart version:** Latest Common-2026 version from `Chart.yaml`, using the v5 OCI/HelmRepository reference (check how scaffolded charts in `kubernetes/apps/` reference `truecharts` in `kubernetes/repositories/`).
2. **Service (`ClusterIP`):**
   - Switch `service.main.type` from `LoadBalancer` to `ClusterIP` on port `9091`.
   - **Add in-place comment** above `type: ClusterIP`:
     ```yaml
     # Previously LoadBalancer with ${AUTHELIA_IP} (<old IP>) — switched to ClusterIP behind Envoy Gateway
     ```
3. **Gateway API (`route.main`) replacing `ingress.main`:**
   - Enable `route.main` pointing to the external Envoy Gateway recorded in Session 2 (`gateway` / `gatewayNamespace`, `hostnames: ["${AUTHELIA_DNS_PREFIX}${DOMAIN_0}"]`).
   - Do **not** attach Authelia auth to Authelia itself.
   - Check whether the Envoy Gateway already terminates wildcard TLS (`domain-0-wildcard`) or if `route.main.integrations.certManager` is needed (match the pattern used by ClusterTool 5.0's own `headlamp` or Envoy Gateway examples).
4. **CNPG Recovery (`dependencies.postgresql`):**
   - Replace `cnpg.main` with:
     ```yaml
     dependencies:
       postgresql:
         enabled: true
         operator:
           pgVersion: 16 # Pin to PG 16 for initial recovery; remove in Session 7 to upgrade to PG 18
           mode: recovery
           cluster:
             instances: 1
             singleNode: true
           recovery:
             method: object_store
             credentials: cloudflare
             revision: "<VERIFIED_AUTHELIA_REV>" # e.g. "3" from Session 1
           backups:
             enabled: true
             credentials: cloudflare
             revision: "<VERIFIED_AUTHELIA_REV_PLUS_1>" # e.g. "4"
     ```
   - Verify exact key names against `charts/library/common/schemas/dependencies/postgresql/operator/`!
5. **Credentials & VolSync:**
   - Keep `credentials.cloudflare` (no `name:` field!) and `persistence.config.volsync` with exact name `authelia-config-2025`, `dest.enabled: true`, `src.enabled: true`.
6. **Authelia App Config & Env:**
   - Carry over `workload.main.podSpec.containers.main.env` (`AUTHELIA_SESSION_SECRET`, `AUTHELIA_IDENTITY_VALIDATION_RESET_PASSWORD_JWT_SECRET`, `AUTHELIA_STORAGE_ENCRYPTION_KEY`) and the `authelia:` block (`server`, `theme`, `totp`, `authentication_backend.ldap` pointing to `ldap://${LLDAP_IP}:3890`, `access_control`, `session.cookies`, `regulation`, `notifier.smtp`).
   - Verify `authelia:` keys against the new Common-2026 `authelia` chart's `values.yaml` in case any chart-specific keys changed.

### Create `reference-grant.yaml` in `authelia` Namespace
Envoy Gateway `SecurityPolicy` objects in other namespaces (`lldap`, `filebrowser`, `qbittorrent-main`, `jackett`, `sonarr`, `radarr`) require a `ReferenceGrant` in `authelia` to call `authelia.authelia.svc.cluster.local:9091`:

```yaml
apiVersion: gateway.networking.k8s.io/v1beta1
kind: ReferenceGrant
metadata:
  name: allow-envoy-securitypolicy-to-authelia
  namespace: authelia
spec:
  from:
    - group: gateway.envoyproxy.io
      kind: SecurityPolicy
      namespace: lldap
    - group: gateway.envoyproxy.io
      kind: SecurityPolicy
      namespace: filebrowser
    - group: gateway.envoyproxy.io
      kind: SecurityPolicy
      namespace: qbittorrent-main
    - group: gateway.envoyproxy.io
      kind: SecurityPolicy
      namespace: jackett
    - group: gateway.envoyproxy.io
      kind: SecurityPolicy
      namespace: sonarr
    - group: gateway.envoyproxy.io
      kind: SecurityPolicy
      namespace: radarr
  to:
    - group: ""
      kind: Service
      name: authelia
```

---

## Step 3: Port `lldap` (`kubernetes/apps/networking/lldap/`)

Create `kubernetes/apps/networking/lldap/app/` (`namespace.yaml`, `helm-release.yaml`, `kustomization.yaml`).

### Key Configuration Adaptations for `lldap/app/helm-release.yaml`
Reference `truecharts-config-2025/clusters/main/kubernetes/networking/lldap/helm-release.yaml` and adapt:
1. **Prune Legacy Boilerplate:** Remove `release_name`, `resources: {}`, `smtp: true`, redundant `LLDAP_HTTP_PORT` / `LLDAP_LDAP_PORT` if chart defaults already set them, and **remove `LLDAP_database_url` (`cnpg-main-urls`)** so the Common-2026 chart automatically binds to `lldap-postgresqlcreds` (`url`).
2. **Services:**
   - Keep `service.main` as `ClusterIP` (port `17170`).
   - Keep `service.ldap` as **`LoadBalancer`** with `loadBalancerIP: ${LLDAP_IP}` (port `3890`, `externalTrafficPolicy: Local`, `integrations.metallb.enabled: true`) so Authelia and any LAN LDAP clients reach it reliably.
3. **Gateway API (`route.main` — Internal Gateway + Authelia Forward-Auth):**
   - Replace `ingress.main` with `route.main` targeting the **internal** Envoy Gateway (`hostnames: ["${LLDAP_DNS_PREFIX}${DOMAIN_0}"]`) so the LLDAP web UI is strictly LAN/VPN only.
   - Enable Envoy Authelia forward-auth:
     ```yaml
     integrations:
       envoy:
         enabled: true
         auth:
           type: authelia
           internalHost: authelia.authelia.svc.cluster.local:9091
     ```
4. **CNPG Recovery (`dependencies.postgresql`):**
   ```yaml
   dependencies:
     postgresql:
       enabled: true
       depconfig:
         postgresqlUsername: lldap
         postgresqlDatabase: lldap
         password: ${LLDAP_CNPG_PASSWORD}
       operator:
         pgVersion: 16 # Pin to PG 16 for initial recovery; remove in Session 7 to upgrade to PG 18
         mode: recovery
         cluster:
           instances: 1
           singleNode: true
         monitoring:
           disableDefaultQueries: false
           enablePodMonitor: true
         recovery:
           method: object_store
           credentials: cloudflare
           revision: "<VERIFIED_LLDAP_REV>" # e.g. "2" from Session 1
         backups:
           enabled: true
           credentials: cloudflare
           revision: "<VERIFIED_LLDAP_REV_PLUS_1>" # e.g. "3"
   ```
5. **VolSync:** Keep `persistence.data.volsync` with exact name `lldap-config-2025`, `dest.enabled: true`, `src.enabled: true`.

---

## Step 4: Port `cloudflared` (`kubernetes/apps/networking/cloudflared/`)

Create `kubernetes/apps/networking/cloudflared/app/` (`namespace.yaml`, `helm-release.yaml`, `kustomization.yaml`):
- Use the latest Common-2026 `cloudflared` chart version.
- Prune legacy `release_name`; keep `TZ: America/Chicago`, `TUNNEL_TOKEN: ${TUNNEL_TOKEN}`, and check `values.yaml` for whether `service.main.enabled: false` / `securityContext` are already chart defaults.

---

## Step 5: Validate Schemas & Offline Helm Template Render

For each of `authelia`, `lldap`, and `cloudflared`:
1. Run schema validation:
   ```bash
   ./scripts/validate-schemas.py kubernetes/apps/networking/authelia
   ./scripts/validate-schemas.py kubernetes/apps/networking/lldap
   ./scripts/validate-schemas.py kubernetes/apps/networking/cloudflared
   ```
2. Run offline `helm template` against the local chart in `/home/andrew/code/truecharts-org/truecharts/charts/stable/<chart>` (or pulled OCI chart) with dummy envsubst values:
   ```bash
   helm template <release> /home/andrew/code/truecharts-org/truecharts/charts/stable/<chart> \
     -f /tmp/<release>-values.yaml \
     --kube-version 1.37.0 \
     --api-versions barmancloud.cnpg.io/v1/ObjectStore
   ```
   - Confirm rendered output includes:
     - `HTTPRoute` (and `SecurityPolicy` for `lldap`)
     - CNPG `Cluster` with `mode: recovery` + `ObjectStore` (`barmancloud.cnpg.io/v1`) using PostgreSQL 16 image
     - VolSync `ReplicationSource` + `ReplicationDestination` with exact legacy restic names

---

## Exit Criteria
- [ ] `authelia`, `lldap`, and `cloudflared` manifests authored cleanly for Common-2026 + Envoy Gateway.
- [ ] `ReferenceGrant` created in `authelia` namespace.
- [ ] `authelia` switched to `ClusterIP` with in-place comment recording previous `${AUTHELIA_IP}`.
- [ ] All 3 charts pass JSON schema validation and offline `helm template` rendering with zero errors.
- [ ] Mark Session 3 complete in [`README.md`](./README.md).
