# Session 1: Pre-Migration Live Backup & Cloudflare Audit

## Objective
Validate against the **currently running `truecharts-config-2025` cluster** that every single stateful workload we intend to migrate has active, recent, readable backups in Cloudflare R2 (VolSync + CNPG), record the exact CNPG backup revisions, inspect Cloudflare Tunnel routes, and prepare helper scripts in `cluster-config-2027`.

> **Safety Rule:** This session is **non-destructive**. Do not delete resources, upgrade charts, or modify the live cluster except to trigger on-demand VolSync/CNPG backups if any are stale or missing.

---

## Prerequisites
- `kubectl` configured and able to reach the live `truecharts-config-2025` cluster.
- Access to Cloudflare R2 credentials (via `truecharts-config-2025` or live Kubernetes secrets) if verifying bucket contents.
- Access to Cloudflare MCP or Cloudflare dashboard to inspect Tunnel `7c39d6eb-5a0e-44f6-8a86-1c8e48b3ed5f`.

---

## Step 1: Verify All Live Stateful Workloads & PVCs

Check every PVC and HelmRelease in the live cluster to confirm no unexpected stateful apps exist outside the 13-app inventory in [`README.md`](./README.md):

```bash
kubectl get helmreleases -A
kubectl get pvc -A
```

Confirm:
- Every active application PVC corresponds to one of the 12 VolSync-backed PVCs or the 2 CNPG clusters (`authelia-cnpg-main`, `lldap-cnpg-main`).
- Flag any PVC that does **not** have a matching `ReplicationSource` or CNPG `Cluster` before proceeding.

---

## Step 2: Audit All 12 VolSync `ReplicationSource`s

Inspect the status, schedule, and last successful sync time of every `ReplicationSource`:

```bash
kubectl get replicationsources -A -o custom-columns=\
NAMESPACE:.metadata.namespace,\
NAME:.metadata.name,\
LAST_SYNC:.status.lastSyncTime,\
DURATION:.status.lastSyncDuration,\
NEXT_SYNC:.status.nextSyncTime,\
SYNCING:.status.conditions[0].status,\
REASON:.status.conditions[0].reason
```

Expected **12** `ReplicationSource` objects:
1. `authelia` — `authelia-config-2025`
2. `lldap` — `lldap-config-2025`
3. `filebrowser` — `filebrowser-config`
4. `filebrowser` — `filebrowser-database`
5. `media` — `plex-config-2025`
6. `qbittorrent-main` — `qbt-config-2025`
7. `jackett` — `jackett-config-2025`
8. `sonarr` — `sonarr-config-2025`
9. `radarr` — `radarr-config`
10. `kavita` — `kavita-config-2025`
11. `sites` — `recipes-config-2025`
12. `sites` — `wedding-config-2025`

### If any `ReplicationSource` is stale (>24h), missing `lastSyncTime`, or failing:
1. Inspect its events and mover pod logs:
   ```bash
   kubectl describe replicationsource <name> -n <namespace>
   kubectl get jobs,pods -n <namespace> | grep volsync
   kubectl logs -n <namespace> <volsync-src-pod>
   ```
2. Trigger a manual sync on any stale source (especially `filebrowser-config` and `filebrowser-database`, which were enabled recently):
   ```bash
   kubectl patch replicationsource <name> -n <namespace> \
     --type merge -p "{\"spec\":{\"trigger\":{\"manual\":\"audit-$(date +%s)\"}}}"
   ```
3. Wait for the manual mover Job to succeed and confirm `lastSyncTime` updates.

### Spot-check R2 Restic Repositories (Recommended)
Verify that the restic repositories in `s3://truecharts-config` are readable and contain recent snapshots (either via `restic snapshots` with the app's `RESTIC_REPOSITORY`/`RESTIC_PASSWORD` from its VolSync secret, or via `aws s3 ls` against R2). Example for checking one app's secret-backed repo:
```bash
# Inspect the secret name referenced by a ReplicationSource:
kubectl get replicationsource <name> -n <namespace> -o jsonpath='{.spec.restic.repository}'
```

---

## Step 3: Audit CNPG PostgreSQL Clusters & Backups (`authelia` & `lldap`)

Check both CNPG clusters, their PostgreSQL versions, WAL archiving status, and recent `Backup` objects:

```bash
kubectl get clusters.postgresql.cnpg.io -A
kubectl get scheduledbackups.postgresql.cnpg.io -A
kubectl get backups.postgresql.cnpg.io -A --sort-by=.metadata.creationTimestamp
```

For both `authelia` (`authelia-cnpg-main`) and `lldap` (`lldap-cnpg-main`), inspect full conditions and Barman configuration:

```bash
kubectl describe cluster authelia-cnpg-main -n authelia | grep -A 25 -E "Status:|Conditions:|Backup:"
kubectl describe cluster lldap-cnpg-main -n lldap | grep -A 25 -E "Status:|Conditions:|Backup:"
```

Verify and **record below** (for Session 3 & Session 6):
- [x] `authelia-cnpg-main`: `ContinuousArchiving: True`, latest `Backup` phase `completed` (`2026-12-04T00:00:02Z`), PG version `16.15`, current `backups.revision` = `"3"` (`serverName: authelia-cnpg-main-r3`), next revision = `"4"`.
- [x] `lldap-cnpg-main`: `ContinuousArchiving: True`, latest `Backup` phase `completed` (`2026-12-04T00:00:02Z`), PG version `16.15`, current `backups.revision` = `"2"` (`serverName: lldap-cnpg-main-r2`), next revision = `"3"`.

If either cluster has no completed backup in the last 24h, trigger an on-demand CNPG backup and confirm it completes:
```bash
kubectl apply -f - <<EOF
apiVersion: postgresql.cnpg.io/v1
kind: Backup
metadata:
  name: manual-audit-$(date +%Y%m%d%H%M)
  namespace: <authelia|lldap>
spec:
  cluster:
    name: <authelia-cnpg-main|lldap-cnpg-main>
EOF
```

---

## Step 4: Audit Cloudflare Zero Trust Tunnel Routes

Inspect the ingress rules on Cloudflare Tunnel `7c39d6eb-5a0e-44f6-8a86-1c8e48b3ed5f` (via Cloudflare MCP `execute` or Cloudflare Zero Trust dashboard).

Record every active public hostname and its **origin service target**:
- Note whether hostnames point to `https://nginx-external.nginx-external.svc.cluster.local:443`, an IP address (`https://<NGINX_EXTERNAL_IP>:443`), or directly to app services.
- Note any route/DNS records for apps no longer exposed externally so they can be pruned from the Cloudflare Tunnel and public DNS:
  - Dropped app: `truenas-access` (`${TRUENAS_DNS_PREFIX}${DOMAIN_0}`)
  - Moving to **Internal** Envoy Gateway (LAN/VPN only): `lldap` (`${LLDAP_DNS_PREFIX}${DOMAIN_0}`) and `jackett` (`${JACKETT_DNS_PREFIX}${DOMAIN_0}`)
- **Important:** Because ClusterTool 5.0.0 replaces `nginx-external` with **Envoy Gateway** (and we are reusing `NGINX_EXTERNAL_IP` for `ENVOY_EXTERNAL_IP`), any tunnel route pointing to the `nginx-external` Kubernetes DNS name will need to be updated in Session 6 to point to Envoy Gateway's Service DNS name or `ENVOY_EXTERNAL_IP`.

### Recorded Tunnel & DNS Audit (2026-12-04 UTC)
- **Tunnel:** `truenas-2023` (`7c39d6eb-5a0e-44f6-8a86-1c8e48b3ed5f`), status `healthy`, `remote_config: true`, config version `95`, `warp-routing.enabled: true`.
- **Origin Service Target (all 11 active hostnames):**
  `https://nginx-external-ingress-nginx-controller.nginx-external.svc.cluster.local:443` (with `originRequest.originServerName` set to each hostname).
  - **Action required in Session 6:** Update all 8 retained routes to Envoy Gateway's external Service DNS name (or `https://<ENVOY_EXTERNAL_IP>:443`).
- **Retained External Routes (8):**
  - `auth.jewell.one` (`authelia`)
  - `qbt.jewell.one` (`qbittorrent-main`)
  - `sonarr.jewell.one` (`sonarr`)
  - `radarr.jewell.one` (`radarr`)
  - `files.jewell.one` (`filebrowser`)
  - `recipes.jewell.one` (`recipes`)
  - `books.jewell.one` (`kavita`)
  - `wedding-merfeld.jewell.one` (`wedding`)
- **Routes & Public DNS CNAMEs to Prune in Session 6 (3):**
  - `ldap.jewell.one` (`lldap` — moving to Internal Envoy Gateway)
  - `truenas.jewell.one` (`truenas-access` — dropped app)
  - `dashboard.jewell.one` (`kubernetes-dashboard` — replaced by `headlamp` on Internal Envoy Gateway)
- **Note:** `jackett.jewell.one` is already absent from both the Cloudflare Tunnel and public DNS.
- **R2 Bucket (`truecharts-config`):** Verified active (`7,466` objects, ~`33.98 GB`, updated `2026-12-04T00:30:00Z`).

---

## Step 5: Copy Helper Scripts & TrueNAS Backup Skill into `cluster-config-2027`

Copy useful validation and TrueNAS VM backup scripts (and the `truenas-vm-backup` skill) from `truecharts-config-2025/` into `cluster-config-2027/`:
- `scripts/truenas-vm-backup.py` (update `DEFAULT_OUTPUT` from `clusters/main/talos/truenas-vm-backup.json` to `talos/truenas-vm-backup.json` for the flattened v5 layout).
- `scripts/validate-schemas.py` (update default search path from `clusters/main/kubernetes` to `kubernetes/apps` and default schema version to Common-2026 `32.x`).
- `.agents/skills/truenas-vm-backup/SKILL.md` (update path references from `clusters/main/talos/truenas-vm-backup.json` to `talos/truenas-vm-backup.json`).

---

## Exit Criteria
- [x] All 12 VolSync `ReplicationSource`s have a successful `lastSyncTime` within the last 24h and zero failing conditions.
- [x] Both CNPG clusters (`authelia`, `lldap`) have healthy WAL archiving and a recent `completed` backup; their exact `revision` numbers are recorded above.
- [x] Cloudflare Tunnel origin targets are documented so Session 6 knows whether any tunnel service URLs need updating.
- [x] Helper scripts are copied/adapted in `cluster-config-2027/scripts/`.
- [x] Mark Session 1 complete in [`README.md`](./README.md).
