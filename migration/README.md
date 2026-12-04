# ClusterTool 5.0.0 & Common-2026 Migration Runbooks

This directory breaks the migration from **`truecharts-config-2025`** (ClusterTool 2.x/3.x, Talos `v1.12.2`, `ingress-nginx`, Common `30.4.x`) to **`cluster-config-2027`** (ClusterTool `5.0.0`, Talos `v1.14.7`, Kubernetes `v1.37.3`, **Envoy Gateway**, **Common-2026 `32.x`**) into **7 self-contained sessions**.

Each session file is designed to be executed in a fresh AI assistant session without needing the full history of previous sessions. Start any session with:

> *"Read `migration/README.md` and execute `migration/0X-<name>.md`."*

---

## Session Index & Progress Tracker

| # | Session Runbook | Goal | Status |
| :--- | :--- | :--- | :---: |
| 1 | [01-backup-audit.md](./01-backup-audit.md) | Audit live cluster backups (VolSync R2 + CNPG PG 16) and Cloudflare Tunnel routes | [x] |
| 2 | [02-cluster-init-and-talos.md](./02-cluster-init-and-talos.md) | Migrate secrets, complete second `clustertool init`, add Deploy Key, tune Talos & system stack | [x] |
| 3 | [03-port-networking-and-auth.md](./03-port-networking-and-auth.md) | Port `authelia`, `lldap`, and `cloudflared` to Common-2026 & Envoy Gateway (+ `ReferenceGrant`) | [x] |
| 4 | [04-port-media-stack.md](./04-port-media-stack.md) | Port `generic-device-plugin`, `plex`, `qbt`, `jackett`, `sonarr`, `radarr`, `kavita` | [x] |
| 5 | [05-port-sites-and-apps.md](./05-port-sites-and-apps.md) | Port `recipes`, `wedding`, `filebrowser`; run `genks`, `genconfig`, `encrypt`, push | [x] |
| 6 | [06-cutover-and-bootstrap.md](./06-cutover-and-bootstrap.md) | Final backups, TrueNAS VM backup & ZFS snapshot, wipe/boot Talos 1.14, `talos apply`, restore | [x] |
| 7 | [07-post-restore-verification-and-pg18.md](./07-post-restore-verification-and-pg18.md) | Verify all apps, switch CNPG to `standalone`, upgrade PostgreSQL `16 → 18`, finalize repo | [ ] |

---

## Key Paths & References

- **Old Live Repo:** `/home/andrew/code/truecharts-config-2025` (`git@github.com:loudestkid/truecharts-config-2025.git`)
- **New Target Repo:** `/home/andrew/code/cluster-config-2027` (`git@github.com:loudestkid/cluster-config-2027.git`)
- **Upstream TrueCharts Catalog:** `/home/andrew/code/truecharts-org/truecharts`
- **Upstream ClusterTool Source:** `/home/andrew/code/truecharts-org/clustertool`
- **ClusterTool 5.0.0 Instructions:** [`../HOW_TO.md`](../HOW_TO.md)
- **Original Pre-Migration Notes:** `/home/andrew/code/truecharts-config-2025/CLUSTERTOOL_MIGRATION.md`
- **TrueNAS Host (VM + NFS):** `192.168.1.80` (SSH: `admin@192.168.1.80`, VM: `talos`, ZVOL: `main/talos-zvol`)
- **Cloudflare R2 Bucket:** `s3://truecharts-config` (`https://5f143f2d731cb90463d072a908fc0431.r2.cloudflarestorage.com`)
- **Cloudflare Zero Trust Tunnel:** `7c39d6eb-5a0e-44f6-8a86-1c8e48b3ed5f`

---

## Locked-In Architectural Decisions

1. **Envoy Gateway IPs:** Reuse the exact MetalLB IPs previously assigned to `NGINX_EXTERNAL_IP` and `NGINX_INTERNAL_IP` for `ENVOY_EXTERNAL_IP` and `ENVOY_INTERNAL_IP` to minimize router/Cloudflare/DNS changes.
2. **Service Types (`ClusterIP` vs. `LoadBalancer`):**
   - **Keep `LoadBalancer`:** `plex` (`${PLEX_IP}:32400`) and `lldap` LDAP service (`${LLDAP_IP}:3890`).
   - **Switch to `ClusterIP` (behind Envoy Gateway):** `authelia`, `qbittorrent-main`, `jackett`, `sonarr`, `radarr` (plus `filebrowser`, `kavita`, `recipes`, `wedding`, `lldap` HTTP which are already `ClusterIP`).
   - **Mandatory Comment Rule:** For every app switched from `LoadBalancer` to `ClusterIP`, leave an in-place YAML comment above `service.main.type: ClusterIP` recording its previous `${<APP>_IP}` variable and literal IP address so it can be re-enabled easily if ever needed.
3. **Gateway API (`internal` vs. `external`) + Authelia Forward-Auth:**
   - Replace all legacy `ingress:` (`nginx`) blocks with Common-2026 `route:` (`HTTPRoute` + Envoy Gateway).
   - **External Envoy Gateway** (internet-reachable via Cloudflare Tunnel, and later direct port-forward for apps like Jellyfin): `authelia`, `qbittorrent-main`, `sonarr`, `radarr`, `kavita`, `recipes`, `wedding`, `filebrowser`.
   - **Internal Envoy Gateway** (strictly LAN/VPN only; prune Cloudflare Tunnel routes): `lldap`, `jackett` (plus cluster UIs like `headlamp`, `longhorn`).
   - Apps protected by Authelia (`lldap`, `filebrowser`, `qbittorrent-main`, `jackett`, `sonarr`, `radarr`) use `route.main.integrations.envoy.auth` (`type: authelia`, `internalHost: authelia.authelia.svc.cluster.local:9091`).
   - A **`ReferenceGrant`** in the `authelia` namespace is required so Envoy `SecurityPolicy` resources in other namespaces can reference `authelia:9091`.
4. **Common-2026 & CNPG Upgrade Path:**
   - All custom apps target the latest **Common-2026 (`32.x`)** major chart versions, with legacy chart-default boilerplate stripped out.
   - Only `authelia` and `lldap` use CNPG (no apps use Valkey, MariaDB, MongoDB, or ClickHouse).
   - Initial bootstrap runs CNPG with `dependencies.postgresql.operator.pgVersion: 16` + `mode: recovery` (using `plugin-barman-cloud`). After verifying recovery and switching to `standalone`, remove `pgVersion: 16` to perform the automated PG `16 → 18` upgrade.

---

## Immutable Secrets & Backup Identifiers (DO NOT CHANGE BEFORE RESTORE)

Keep these values identical to `truecharts-config-2025` until Session 7 is complete:
- **R2 Credentials:** `VOLSYNC_ACCESS_KEY`, `VOLSYNC_SECRET_KEY`, `VOLSYNC_S3_URL`, `VOLSYNC_BUCKET_NAME`
- **VolSync Restic Encryption Keys:** `AUTHELIA_CONFIG_ENCRYPTION_KEY`, `LLDAP_CONFIG_ENCRYPTION_KEY`, `FILES_CONFIG_ENCRYPTION_KEY`, `PLEX_CONFIG_ENCRYPTION_KEY`, `QBT_CONFIG_ENCRYPTION_KEY`, `JACKETT_CONFIG_ENCRYPTION_KEY`, `SONARR_CONFIG_ENCRYPTION_KEY`, `RADARR_CONFIG_ENCRYPTION_KEY`, `KAVITA_CONFIG_ENCRYPTION_KEY`, `RECIPES_CONFIG_ENCRYPTION_KEY`, `WEDDING_CONFIG_ENCRYPTION_KEY`
- **Auth/DB Secrets:** `AUTHELIA_ENCRYPTION_KEY`, `LLDAP_KEY_FILE`, `LLDAP_CNPG_PASSWORD`, `LLDAP_USER_PASSWORD`

---

## Custom Workload Inventory (12 Releases + Device Plugin)

| App | Target Path (`kubernetes/apps/...`) | Namespace | Chart | VolSync Restic Name(s) | CNPG | Service Type | Route / Auth |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- |
| `authelia` | `networking/authelia` | `authelia` | `authelia` | `authelia-config-2025` | PG 16 | `ClusterIP` *(was LB)* | External Envoy (no auth) |
| `lldap` | `networking/lldap` | `lldap` | `lldap` | `lldap-config-2025` | PG 16 | HTTP `ClusterIP`, LDAP `LB` | **Internal** Envoy + Authelia |
| `cloudflared` | `networking/cloudflared` | `cloudflared` | `cloudflared` | None (stateless) | — | Disabled | None |
| `generic-device-plugin` | `system/generic-device-plugin` | `generic-device-plugin` | `generic-device-plugin` | None (DaemonSet for `/dev/net/tun`) | — | None | None |
| `plex` | `media/plex` | `plex` | `plex` | `plex-config-2025` (256Gi PVC, 25Gi cache) | — | `LoadBalancer` (`${PLEX_IP}`) | None (direct LB + NFS) |
| `qbittorrent-main` | `media/qbt` | `qbittorrent-main` | `qbittorrent` | `qbt-config-2025` (128Gi PVC) | — | `ClusterIP` *(was LB)* | External Envoy + Authelia + Gluetun VPN |
| `jackett` | `media/jackett` | `jackett` | `jackett` | `jackett-config-2025` | — | `ClusterIP` *(was LB)* | **Internal** Envoy + Authelia |
| `sonarr` | `media/sonarr` | `sonarr` | `sonarr` | `sonarr-config-2025` | — | `ClusterIP` *(was LB)* | External Envoy + Authelia |
| `radarr` | `media/radarr` | `radarr` | `radarr` | `radarr-config` | — | `ClusterIP` *(was LB)* | External Envoy + Authelia |
| `kavita` | `media/kavita` | `kavita` | `kavita` | `kavita-config-2025` | — | `ClusterIP` | External Envoy (no auth) |
| `recipes` | `sites/recipes` | `recipes` | `grav` | `recipes-config-2025` | — | `ClusterIP` | External Envoy (no auth) |
| `wedding` | `sites/wedding` | `wedding` | `grav` | `wedding-config-2025` | — | `ClusterIP` | External Envoy (no auth) + NFS |
| `filebrowser` | `other/filebrowser` | `filebrowser` | `filebrowser` | `filebrowser-config`, `filebrowser-database` | — | `ClusterIP` | External Envoy + Authelia + NFS |
