# Session 7: Post-Restore Verification, CNPG Standalone Cutover & PostgreSQL 18 Upgrade

## Objective
Verify every restored application end-to-end, switch `authelia` and `lldap` CNPG clusters from `recovery` to `standalone`, perform the controlled **PostgreSQL 16 → 18** upgrade with fresh backups at each stage, verify ongoing VolSync backups, and finalize `cluster-config-2027` documentation.

---

## Prerequisites
- Session 6 complete (cluster bootstrapped, Flux reconciled, VolSync & CNPG PG 16 restores healthy).

---

## Step 1: End-to-End Application Verification

Verify every single workload is running with its restored data:

1. **Auth & Identity:**
   - Log into `https://${AUTHELIA_DNS_PREFIX}${DOMAIN_0}` with existing user + 2FA/TOTP (proves `AUTHELIA_ENCRYPTION_KEY` + PG 16 DB + LDAP bind to `lldap` all work).
   - Access `https://${LLDAP_DNS_PREFIX}${DOMAIN_0}` (proves Envoy Gateway `SecurityPolicy` + `ReferenceGrant` + Authelia forward-auth + LLDAP PG 16 DB all work).
2. **Protected Web Apps (Envoy Gateway + Authelia Forward-Auth):**
   - `filebrowser` (`https://${FILES_DNS_PREFIX}${DOMAIN_0}`): verify login, config/DB restored, and `/data` NFS browseable.
   - `qbittorrent-main` (`https://${QBT_DNS_PREFIX}${DOMAIN_0}`): verify torrents/settings restored, Gluetun ProtonVPN connected, and `qbitportforward` CronJob succeeding.
   - `jackett`, `sonarr`, `radarr`: verify configs, indexers, libraries, and `/media` NFS access.
3. **Public / Direct Apps:**
   - `plex` (`${PLEX_IP}:32400`): verify library metadata restored and playback works.
   - `kavita` (`https://${KAVITA_DNS_PREFIX}${DOMAIN_0}`): verify library & users restored.
   - `recipes` & `wedding` (`https://${RECIPES_DNS_PREFIX}${DOMAIN_0}`, `https://${WEDDING_DNS_PREFIX}${DOMAIN_0}`): verify pages load and wedding NFS media loads.
4. **System Stack:**
   - `headlamp` (`${HEADLAMP_IP}`), `longhorn` (check disk at `/var/mnt/longhorn`), `blocky`, `cert-manager` (`domain-0-wildcard` Ready), `tuppr`.

---

## Step 2: CNPG Phase A — Switch `authelia` & `lldap` from `recovery` to `standalone` (Still Pinned to PG 16)

Once both `authelia` and `lldap` are confirmed healthy with restored data:

1. Edit `kubernetes/apps/networking/authelia/app/helm-release.yaml` and `kubernetes/apps/networking/lldap/app/helm-release.yaml`:
   - Change `dependencies.postgresql.operator.mode: recovery` → **`standalone`**.
   - **Remove the entire `recovery:` block** (strict Common-2026 schema rejects `recovery:` when unused or `enabled: false`).
   - **Keep `pgVersion: 16`** for this commit.
   - **Keep the incremented `backups.revision`** (e.g., `"4"` for `authelia`, `"3"` for `lldap`).
2. Validate schemas (`./scripts/validate-schemas.py`), commit, and push to `main`.
3. Reconcile Flux and verify both clusters remain `Cluster in healthy state`:
   ```bash
   kubectl get clusters.postgresql.cnpg.io -A
   ```
4. **Take a fresh PG 16 backup** of both `authelia` and `lldap` before upgrading to PG 18, and wait for `completed`:
   ```bash
   kubectl apply -f - <<EOF
   apiVersion: postgresql.cnpg.io/v1
   kind: Backup
   metadata:
     name: pre-pg18-$(date +%Y%m%d%H%M)
     namespace: authelia
   spec:
     cluster:
       name: authelia-cnpg-main
   ---
   apiVersion: postgresql.cnpg.io/v1
   kind: Backup
   metadata:
     name: pre-pg18-$(date +%Y%m%d%H%M)
     namespace: lldap
   spec:
     cluster:
       name: lldap-cnpg-main
   EOF
   kubectl get backups.postgresql.cnpg.io -A --sort-by=.metadata.creationTimestamp
   ```

---

## Step 3: CNPG Phase B — Upgrade PostgreSQL `16 → 18`

Per the Common-2026 rollout guide, removing `pgVersion: 16` triggers CNPG's automated in-place `pg_upgrade` to PostgreSQL 18 (Debian Trixie):

1. Remove `pgVersion: 16` from `dependencies.postgresql.operator` in both:
   - `kubernetes/apps/networking/authelia/app/helm-release.yaml`
   - `kubernetes/apps/networking/lldap/app/helm-release.yaml`
2. Validate schemas, commit, and push to `main`.
3. Monitor the automated `pg_upgrade` process:
   ```bash
   kubectl get clusters.postgresql.cnpg.io -A -w
   kubectl get pods -n authelia -n lldap
   ```
4. Once both clusters report `Cluster in healthy state` on **PostgreSQL 18**, re-verify Authelia login + 2FA and LLDAP UI.
5. **Take a fresh PostgreSQL 18 backup immediately** (PG 16 backups cannot be used for PITR into PG 18):
   ```bash
   kubectl apply -f - <<EOF
   apiVersion: postgresql.cnpg.io/v1
   kind: Backup
   metadata:
     name: post-pg18-$(date +%Y%m%d%H%M)
     namespace: authelia
   spec:
     cluster:
       name: authelia-cnpg-main
   ---
   apiVersion: postgresql.cnpg.io/v1
   kind: Backup
   metadata:
     name: post-pg18-$(date +%Y%m%d%H%M)
     namespace: lldap
   spec:
     cluster:
       name: lldap-cnpg-main
   EOF
   kubectl get backups.postgresql.cnpg.io -A --sort-by=.metadata.creationTimestamp
   ```

---

## Step 4: Verify Ongoing Backups, Port AI Guides & In-Repo Skills, & Clean Up

1. Verify all 12 VolSync `ReplicationSource`s are running cleanly on the new cluster:
   ```bash
   kubectl get replicationsources -A
   ```
2. **Port & Adapt AI Workspace Guides (`GEMINI.md`, `CLAUDE.md`, `AGENTS.md`):**
   - Port `truecharts-config-2025/AGENTS.md` (with `GEMINI.md` and `CLAUDE.md` kept in sync via symlinks or copies, matching the old repo's setup) into `/home/andrew/code/cluster-config-2027/`.
   - Update all references for `cluster-config-2027`:
     - Flattened directory structure (`talos/`, `kubernetes/apps/`, `kubernetes/config/cluster-secrets.sops.yaml`, `kubernetes/repositories/`, `kubernetes/flux-entry/`).
     - ClusterTool 5.0.0 CLI workflow (`./clustertool decrypt`, `genks`, `genconfig`, `encrypt`, `talos apply`, `talos upgrade`).
     - Envoy Gateway + Gateway API (`route` + `SecurityPolicy` + `ReferenceGrant`) replacing `ingress-nginx`.
     - Common-2026 (`32.x`) strict schema and `dependencies.postgresql` + `plugin-barman-cloud` conventions (now on PostgreSQL 18).
3. **Port & Adapt Remaining In-Repo Skills & Scripts:**
   - Port `truecharts-config-2025/scripts/investigate-upgrade.py` into `cluster-config-2027/scripts/investigate-upgrade.py`, updating paths from `clusters/main/clusterenv.yaml` → `kubernetes/config/cluster-secrets.sops.yaml` and `clusters/main/kubernetes/` → `kubernetes/apps/` (and supporting `--api-versions barmancloud.cnpg.io/v1/ObjectStore`).
   - Port `truecharts-config-2025/.agents/skills/major-upgrade-investigator/SKILL.md` into `cluster-config-2027/.agents/skills/major-upgrade-investigator/SKILL.md`, updating repo name and secret/app path references.
   - Recreate `.claude/skills/` symlinks (pointing to `../../.agents/skills/major-upgrade-investigator` and `../../.agents/skills/truenas-vm-backup`) if you use Claude Code alongside Antigravity/Gemini.
4. Once you have run stably on the new cluster for a week or two, you may optionally remove the TrueNAS rollback ZFS snapshot (`main/talos-zvol@pre-ct5-migration-<YYYYMMDD>`) to reclaim space and archive or remove the `migration/` folder.

---

## Exit Criteria
- [ ] All 13 custom apps + system stack verified working end-to-end.
- [ ] `authelia` and `lldap` switched to `mode: standalone` and upgraded cleanly to **PostgreSQL 18** with fresh PG 18 backups completed.
- [ ] All 12 VolSync `ReplicationSource`s syncing cleanly to R2.
- [ ] `GEMINI.md`, `CLAUDE.md`, `AGENTS.md`, `scripts/investigate-upgrade.py`, and in-repo skills (`.agents/skills/` + `.claude/skills/`) ported and adapted for `cluster-config-2027`.
- [ ] Mark Session 7 complete in [`README.md`](./README.md) — **Migration Complete!**
