# Session 2: Secrets Migration, Second `clustertool init`, & Talos/System Tuning

## Objective
Populate `kubernetes/config/cluster-secrets.sops.yaml` with the migrated secrets from `truecharts-config-2025`, complete the second `./clustertool init` pass to scaffold the full ClusterTool 5.0.0 Kubernetes tree, configure the GitHub Deploy Key, and review/tune the Talos patches and built-in system charts.

---

## Prerequisites
- Session 1 ([`01-backup-audit.md`](./01-backup-audit.md)) completed.
- First `./clustertool init` pass has already been run (`RUNAGAIN` exists in `/home/andrew/code/cluster-config-2027`).
- Access to `/home/andrew/code/truecharts-config-2025` (including its `age.agekey` and `./forgetool` or `./clustertool` to decrypt `clusterenv.yaml`).

---

## Step 1: Decrypt Old Secrets & Populate `cluster-secrets.sops.yaml`

1. Temporarily decrypt `/home/andrew/code/truecharts-config-2025/clusters/main/clusterenv.yaml`:
   ```bash
   cd /home/andrew/code/truecharts-config-2025
   ./forgetool decrypt
   ```
2. Edit `/home/andrew/code/cluster-config-2027/kubernetes/config/cluster-secrets.sops.yaml` under `stringData:`:
   - **Required Renames & Formatting:**
     - `MASTER1IP: 192.168.1.81/24` → **`CONTROL1IP: "192.168.1.81"`** (bare IP, **strip `/24`**; drop `MASTER2IP` / `MASTER3IP`).
     - `GITHUB_REPOSITORY` → **`GIT_REPOSITORY: "ssh://git@github.com/loudestkid/cluster-config-2027.git"`**.
     - `NGINX_INTERNAL_IP` → **`ENVOY_INTERNAL_IP`** (reuse exact same IP).
     - `NGINX_EXTERNAL_IP` → **`ENVOY_EXTERNAL_IP`** (reuse exact same IP).
     - `DASHBOARD_IP` → **`HEADLAMP_IP`** (reuse exact same IP).
     - **Quote all numeric and boolean values** (e.g., `JACKETT_PORT: "9117"`). ClusterTool 5.0 `encrypt` rejects non-string `stringData` values.
   - **Keep Immutable Backup & Auth Secrets Identical:**
     - `VOLSYNC_ACCESS_KEY`, `VOLSYNC_SECRET_KEY`, `VOLSYNC_S3_URL`, `VOLSYNC_BUCKET_NAME`
     - All 11 `*_CONFIG_ENCRYPTION_KEY` values
     - `AUTHELIA_ENCRYPTION_KEY`, `AUTHELIA_SESSION_KEY`, `AUTHELIA_JWT_KEY`, `AUTHELIA_LDAP_USER_VALUE`, `AUTHELIA_DNS_PREFIX`
     - `LLDAP_KEY_FILE`, `LLDAP_CNPG_PASSWORD`, `LLDAP_USER_PASSWORD`, `LLDAP_IP`, and all `LLDAP_*` / `SMTP_HOST` vars
     - `TUNNEL_TOKEN`, `TRUENAS_IP`, `MEDIA_PATH`, `SITES_MEDIA_PATH`, `PLEX_IP`, `PLEX_CLAIM_TOKEN`, `VPN_WIREGUARD_PRIVATE_KEY`, `QBT_*`, `JACKETT_*`, `SONARR_*`, `RADARR_*`, `KAVITA_*`, `FILES_*`, `RECIPES_*`, `WEDDING_*`
   - **Retire / Comment Legacy Keys:**
     - Drop unused keys: `DOMAIN_0_OLD_CLOUDFLARE_TOKEN`, `GITHUB_WEBHOOK_TOKEN`, `VPN_ENDPOINT_IP`, `VPN_ENDPOINT_PORT`, `VPN_WIREGUARD_ADDRESSES`, `VPN_WIREGUARD_PUBLIC_KEY`, `TRUENAS_DNS_PREFIX` (since `truenas-access` is being dropped).
     - For web-only apps moving to `ClusterIP` (`AUTHELIA_IP`, `QBT_IP`, `JACKETT_IP`, `SONARR_IP`, `RADARR_IP`), either keep them commented out in `cluster-secrets.sops.yaml` for reference (and note their values for the in-place `helm-release.yaml` comments in Sessions 3 & 4) so they aren't lost.
3. **Immediately re-encrypt `truecharts-config-2025`** so no plaintext secrets remain there:
   ```bash
   cd /home/andrew/code/truecharts-config-2025
   ./forgetool encrypt
   git status
   ```

---

## Step 2: Run Second `./clustertool init` Pass & Configure GitHub Deploy Key

1. Run the second `init` pass in `cluster-config-2027`:
   ```bash
   cd /home/andrew/code/cluster-config-2027
   ./clustertool init
   ```
   - Verify `RUNAGAIN` is removed and `kubernetes/apps/`, `kubernetes/repositories/`, `kubernetes/flux-entry/`, `kubernetes/apps/flux-system/flux-instance/app/deploy-key.sops.yaml`, `kubernetes/apps/flux-system/sops-age.sops.yaml`, and `ssh-public-key.txt` are created.
   - Verify `.git/hooks/pre-commit` is installed.
2. Back up `age.agekey` securely outside the repo (it is gitignored, and you need it to decrypt a fresh clone).
3. Add the contents of `ssh-public-key.txt` as a **Deploy Key with write access** on `https://github.com/loudestkid/cluster-config-2027/settings/keys`.
4. Clean up the extracted release tarball directory `_clustertool_5.0.0_linux_amd64/` (or add it to `.gitignore`) so it isn't accidentally committed.

---

## Step 3: Review & Tune Talos Configuration (`talos/`)

Compare `talos/clustertool.yaml` and `talos/patches/` against `truecharts-config-2025/clusters/main/talos/talconfig.yaml`:

1. **`talos/clustertool.yaml`:**
   - Confirm `clusterName: main`, `talosVersion: v1.14.7`, `kubernetesVersion: v1.37.3`, and single node `control-1` (`role: control-plane`, `address: ${CONTROL1IP}`).
   - Confirm `bootstrap.crd` (`kube-prometheus-stack`, `envoy-gateway`) and `bootstrap.steps` (`cert-manager`, `clusterissuer`, `metallb`, `metallb-config`, `snapshot-controller`, `longhorn`, `volumeSnapshotClass.yaml`, `volsync`, `cloudnative-pg`, `plugin-barman-cloud`, `flux-operator`, `flux-instance`).
2. **`talos/patches/nodes/control-1/`:**
   - `00-install.yaml`: Confirm schematic `88d1f7a5c4f1d3aba7df787c448c1d3d008ed29cfb34af53fa0df4336a56040b` (includes `iscsi-tools`, `qemu-guest-agent`, `util-linux-tools`) and disk selector (`disk.size <= 2000u * GB` matches the TrueNAS VM disk).
   - `10-hostname.yaml`: Confirm `hostname: k8s-control-1`.
   - `20-network.yaml`: Confirm `address: ${CONTROL1IP}/24` and `gateway: ${GATEWAY}` with `mgmt` `LinkAliasConfig` (`match: true` works for the single-NIC TrueNAS VM).
   - **Optional node labels:** If you still want `main: "yes"`, `hasGpu: "yes"`, `plexCapable: "yes"` (from old `talconfig.yaml`), add a small node patch; otherwise omit if unused.
3. **`talos/patches/all/`:**
   - Verify `31-storage.yaml` defines `UserVolumeConfig` directory volumes `longhorn` (`/var/mnt/longhorn`) and `openebs` (`/var/mnt/openebs`).
   - Verify `43-nfs.yaml` sets NFS 4.2 mount options (`nfsvers=4.2`, `hard=True`, `nconnect=16`, `noatime=True`).
   - Verify `60-security.yaml` has `workloadIsolation: false` (required for Longhorn iSCSI and device plugins on Talos 1.14).

---

## Step 4: Review Scaffolded System Charts (`kubernetes/apps/`)

Inspect the newly scaffolded system charts and note their exact names/settings for Sessions 3–5:
- **Envoy Gateway** (`kubernetes/apps/networking/envoy-gateway/` or similar):
  - **Record the exact Gateway names and namespace** (e.g., `external` / `internal` in namespace `envoy-gateway` or `networking`) and the Envoy Gateway external `Service` name/namespace! Sessions 3, 4, and 5 need these exact `gateway` and `gatewayNamespace` values for every app's `route.main`.
- **Longhorn** (`kubernetes/apps/system/longhorn/app/helm-release.yaml`):
  - Confirm `defaultSettings.defaultDataPath: /var/mnt/longhorn` and single-node replica count (`1` for single-node cluster).
- **OpenEBS** (`kubernetes/apps/system/openebs/app/helm-release.yaml`):
  - Confirm `localpv-provisioner.localpv.basePath: /var/mnt/openebs`.
- **ClusterIssuer** (`kubernetes/apps/networking/clusterissuer/` or `system/clusterissuer/`):
  - Confirm the ACME issuer name (e.g., `domain-0-le-prod`) and wildcard certificate `domain-0-wildcard` match what Envoy Gateway expects.
- **Blocky & MetalLB & Headlamp & CNPG + `plugin-barman-cloud`:**
  - Verify `BLOCKY_IP`, `METALLB_RANGE`, `HEADLAMP_IP`, and `cnpg-system` (`cloudnative-pg` + `plugin-barman-cloud`) look right and require no unexpected extra variables.

Record the discovered Envoy Gateway details here for Sessions 3–5:
- External Gateway name: `envoy-external` / namespace: `envoy-gateway` (MetalLB IP `${ENVOY_EXTERNAL_IP}` = `192.168.1.222`)
- Internal Gateway name: `envoy-internal` / namespace: `envoy-gateway` (MetalLB IP `${ENVOY_INTERNAL_IP}` = `192.168.1.221`)
- ClusterIssuer name: `domain-0-le-prod` (wildcard cert `domain-0-wildcard`, Secret `certificate-issuer-domain-0-wildcard`)
- Legacy LoadBalancer IPs (commented in `cluster-secrets.sops.yaml` for in-place `helm-release.yaml` comments in Sessions 3 & 4):
  - `AUTHELIA_IP`: `192.168.1.174`
  - `QBT_IP`: `192.168.1.150`
  - `JACKETT_IP`: `192.168.1.152`
  - `SONARR_IP`: `192.168.1.151`
  - `RADARR_IP`: `192.168.1.153`

---

## Exit Criteria
- [x] `kubernetes/config/cluster-secrets.sops.yaml` is populated with all required secrets/variables (all numbers/booleans quoted) and `truecharts-config-2025` is re-encrypted.
- [x] Second `./clustertool init` completed cleanly (`RUNAGAIN` gone, `kubernetes/apps/` scaffolded).
- [x] `ssh-public-key.txt` added as a read/write Deploy Key on `loudestkid/cluster-config-2027`.
- [x] Talos patches and scaffolded system charts reviewed; exact Envoy Gateway names/namespaces recorded above.
- [x] Mark Session 2 complete in [`README.md`](./README.md).
