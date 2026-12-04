# Session 4: Port Media Stack & Device Plugin

## Objective
Generate clean, schema-valid **Common-2026 (`32.x`)** manifests for `generic-device-plugin` (if still needed) and the 6 media apps (`plex`, `qbittorrent-main`, `jackett`, `sonarr`, `radarr`, `kavita`), stripping legacy chart-default boilerplate, migrating web apps to `ClusterIP` (with previous LoadBalancer IP comments) behind **Envoy Gateway + Authelia**, and preserving all VolSync restic names and NFS mounts.

---

## Prerequisites
- Session 2 complete (Envoy Gateway `gateway` / `gatewayNamespace` recorded).
- Session 3 complete (upstream TrueCharts catalog synced and `authelia` `ReferenceGrant` in place).

---

## Step 1: Check Latest Common-2026 Chart Versions & `generic-device-plugin` Requirement

Inspect `Chart.yaml` and `values.yaml` in `/home/andrew/code/truecharts-org/truecharts/charts/` for:
- `generic-device-plugin`
- `plex`
- `qbittorrent` (also inspect `charts/library/common/` gluetun addon docs/templates to confirm whether `truecharts.org/tun: 1` is still used by Common-2026 `addons.gluetun`)
- `jackett`
- `sonarr`
- `radarr`
- `kavita`

If `addons.gluetun` still uses `truecharts.org/tun: 1`:
- Port `generic-device-plugin` to `kubernetes/apps/system/generic-device-plugin/app/` (`namespace.yaml`, `helm-release.yaml`, `kustomization.yaml`) with its latest chart version and `values: {}` (never bare `values:` which parses as `null`).

---

## Step 2: Port `plex` (`kubernetes/apps/media/plex/`)

Reference `truecharts-config-2025/clusters/main/kubernetes/media/plex/helm-release.yaml`:
- **Namespace:** `media` (shared namespace; create `namespace.yaml` in `kubernetes/apps/media/plex/app/` or at `kubernetes/apps/media/` — verify with `genks` in Session 5).
- **Service (`LoadBalancer` — KEPT):**
  - Keep `service.main` as `LoadBalancer` with `loadBalancerIP: ${PLEX_IP}`, `externalTrafficPolicy: Local`, port `32400`, `integrations.metallb.enabled: true`.
- **Persistence & VolSync:**
  - `config`: `size: 256Gi`, VolSync restic name **`plex-config-2025`**, `dest.enabled: true`, `src.enabled: true`, `src.cacheCapacity: 25Gi`.
  - `transcode`: `type: emptyDir`, `medium: Memory`, `mountPath: /transcode`.
  - `media`: `type: nfs`, `server: ${TRUENAS_IP}`, `path: ${MEDIA_PATH}`, `mountPath: /media`.
- **Plex Settings & Resources:**
  - Keep `plex` settings (`additionalAdvertiseURL`, `disableGDM: true`, `requireHTTPS: false`, `serverIP: ${PLEX_IP}`), `resources` (`4000m`/`24Gi` limits, `500m`/`2000Mi` requests), and `ALLOWED_NETWORKS` / `PLEX_CLAIM`.
  - Prune `release_name: plex` and unused `ingress.main.enabled: false` if default.

---

## Step 3: Port `qbittorrent-main` (`kubernetes/apps/media/qbt/`)

Reference `truecharts-config-2025/clusters/main/kubernetes/media/qbt/helm-release.yaml`:
- **Namespace & Release Name:** `qbittorrent-main` (keep identical so VolSync and service names match).
- **Service (`ClusterIP`):**
  - Switch `service.main.type` from `LoadBalancer` to `ClusterIP` (port `10095`).
  - **Add in-place comment** above `type: ClusterIP`:
    ```yaml
    # Previously LoadBalancer with ${QBT_IP} (<old IP>) — switched to ClusterIP behind Envoy Gateway
    ```
  - Keep `service.gluetun` (`ClusterIP:8000`) and `service.torrent` (`ClusterIP:51820` TCP/UDP) only if not already chart defaults.
- **Gateway API (`route.main` + Authelia):**
  - Replace `ingress.main` with Envoy Gateway `route.main` (`hostnames: ["${QBT_DNS_PREFIX}${DOMAIN_0}"]`) + `integrations.envoy.auth` (`type: authelia`, `internalHost: authelia.authelia.svc.cluster.local:9091`).
- **Gluetun & Port Forwarding:**
  - Check Common-2026 `qbittorrent` `values.yaml` for any changes to `addons.gluetun` and `qbitportforward` (verify whether the `sed 's|/v1/portforward|/v1/openvpn/portforwarded|g'` workaround and `gluetun-auth-config` ConfigMap are still required in the latest chart!).
  - Keep ProtonVPN WireGuard settings (`VPN_SERVICE_PROVIDER: protonvpn`, `WIREGUARD_PRIVATE_KEY: ${VPN_WIREGUARD_PRIVATE_KEY}`, `SERVER_COUNTRIES: Netherlands`, `PORT_FORWARD_ONLY: "on"`, `VPN_PORT_FORWARDING: "on"`, `FIREWALL_INPUT_PORTS: "10095,8000"`, `FIREWALL_OUTBOUND_SUBNETS`).
- **Persistence & VolSync:**
  - `config`: `size: 128Gi`, VolSync restic name **`qbt-config-2025`**, `dest.enabled: true`, `src.enabled: true`.
  - `media`: NFS `${TRUENAS_IP}:${MEDIA_PATH}` at `/media`.
- **Prune Boilerplate:** Remove `release_name`, `resources: {}`, and any `workload.main` env/defaults already set by the chart.

---

## Step 4: Port `jackett`, `sonarr`, `radarr`, and `kavita`

Create clean Common-2026 manifests under `kubernetes/apps/media/{jackett,sonarr,radarr,kavita}/app/`:

1. **`jackett`** (namespace `jackett`):
   - **Service:** Switch `service.main` to `ClusterIP` on port `${JACKETT_PORT}` with in-place comment:
     `# Previously LoadBalancer with ${JACKETT_IP} (<old IP>) — switched to ClusterIP behind Envoy Gateway`
   - **Route:** **Internal** Envoy Gateway (`${JACKETT_DNS_PREFIX}${DOMAIN_0}`, LAN/VPN only) + Authelia forward-auth.
   - **VolSync:** `config` PVC, restic name **`jackett-config-2025`**, `dest.enabled: true`, `src.enabled: true`.
   - **Prune:** Remove `release_name`, `resources: {}`, and check if `securityContext` `runAsUser: 0` is still needed.

2. **`sonarr`** (namespace `sonarr`):
   - **Service:** Switch `service.main` to `ClusterIP` (port `8989`) with in-place comment:
     `# Previously LoadBalancer with ${SONARR_IP} (<old IP>) — switched to ClusterIP behind Envoy Gateway`
   - **Route:** External Envoy Gateway (`${SONARR_DNS_PREFIX}${DOMAIN_0}`) + Authelia forward-auth.
   - **VolSync & NFS:** `config` PVC with restic name **`sonarr-config-2025`** (`dest.enabled: true`, `src.enabled: true`), `media` NFS `${TRUENAS_IP}:${MEDIA_PATH}`.
   - **Prune Heavy Boilerplate:** Strip copied chart defaults (`exportarrImage`, `workload.exportarr`, `workload.main` probes, `service.metrics`, `metrics.main`, `release_name`, `updated: true`, `resources: {}`). Keep only genuine overrides (e.g., `TZ: America/Chicago`, `SONARR__AUTHENTICATION_METHOD` if needed to disable built-in auth behind Authelia).

3. **`radarr`** (namespace `radarr`):
   - **Service:** Switch `service.main` to `ClusterIP` (port `7878`) with in-place comment:
     `# Previously LoadBalancer with ${RADARR_IP} (<old IP>) — switched to ClusterIP behind Envoy Gateway`
   - **Route:** External Envoy Gateway (`${RADARR_DNS_PREFIX}${DOMAIN_0}`) + Authelia forward-auth.
   - **VolSync & NFS:** `config` PVC with restic name **`radarr-config`** *(note: NOT `-2025`!)* (`dest.enabled: true`, `src.enabled: true`), `media` NFS `${TRUENAS_IP}:${MEDIA_PATH}`.
   - **Prune Heavy Boilerplate:** Same cleanup as `sonarr`.

4. **`kavita`** (namespace `kavita`):
   - **Service:** Keep `ClusterIP` (port `5000`).
   - **Route:** External Envoy Gateway (`${KAVITA_DNS_PREFIX}${DOMAIN_0}`), **no** Authelia forward-auth (Kavita uses its own auth).
   - **Persistence & VolSync:** `config` PVC with restic name **`kavita-config-2025`** (`dest.enabled: true`, `src.enabled: true`), `manga.enabled: false`, `media` NFS `${TRUENAS_IP}:${MEDIA_PATH}`.

---

## Step 5: Validate Schemas & Offline Helm Template Render

Run `./scripts/validate-schemas.py` and offline `helm template --kube-version 1.37.0` on every chart created in this session (`generic-device-plugin`, `plex`, `qbt`, `jackett`, `sonarr`, `radarr`, `kavita`):
- Confirm zero schema errors.
- Confirm `HTTPRoute` + Envoy `SecurityPolicy` render cleanly for `qbt`, `jackett`, `sonarr`, `radarr` (and `HTTPRoute` without auth for `kavita`).
- Confirm all 6 VolSync `ReplicationSource` / `ReplicationDestination` pairs match their exact legacy restic names (`plex-config-2025`, `qbt-config-2025`, `jackett-config-2025`, `sonarr-config-2025`, `radarr-config`, `kavita-config-2025`).

---

## Exit Criteria
- [ ] All 6 media apps (and `generic-device-plugin` if needed) authored cleanly for Common-2026 + Envoy Gateway.
- [ ] `qbt`, `jackett`, `sonarr`, and `radarr` switched to `ClusterIP` with in-place comments recording their previous LoadBalancer IP variables/addresses.
- [ ] All manifests pass schema validation and offline `helm template` rendering.
- [ ] Mark Session 4 complete in [`README.md`](./README.md).
