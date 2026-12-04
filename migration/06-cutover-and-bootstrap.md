# Session 6: Final Pre-Cutover Backups, TrueNAS VM Snapshot & Fresh Talos 1.14 Bootstrap

## Objective
Take final pre-cutover VolSync and CNPG backups on the live cluster, snapshot the TrueNAS `talos` VM zvol for instant rollback, wipe/boot the VM with Talos `v1.14.7`, bootstrap the fresh ClusterTool 5.0.0 cluster, monitor Flux + VolSync + CNPG restores, and update Cloudflare Tunnel targets if needed.

> **Rollback Guarantee:** Step 2 creates a cold ZFS snapshot of `main/talos-zvol` on TrueNAS (`192.168.1.80`). If anything goes wrong during bootstrap or restore, stop the VM, run `zfs rollback main/talos-zvol@pre-ct5-migration-<YYYYMMDD>`, and boot the VM to immediately return to the working `truecharts-config-2025` cluster.

---

## Prerequisites
- Sessions 1–5 complete (`cluster-config-2027` pushed to `origin/main` and GitHub Deploy Key configured).
- Talos `v1.14.7` Image Factory ISO downloaded and available on TrueNAS (schematic `88d1f7a5c4f1d3aba7df787c448c1d3d008ed29cfb34af53fa0df4336a56040b`, URL: `https://factory.talos.dev/image/88d1f7a5c4f1d3aba7df787c448c1d3d008ed29cfb34af53fa0df4336a56040b/v1.14.7/metal-amd64.iso`).

---

## Step 1: Trigger Final Backups on Live `truecharts-config-2025` Cluster

1. Verify all 12 VolSync `ReplicationSource`s have synced recently; trigger a manual sync on any app with changes since the last nightly run:
   ```bash
   kubectl get replicationsources -A
   ```
2. Trigger final on-demand CNPG backups for `authelia` and `lldap` and wait until both reach `completed`:
   ```bash
   kubectl apply -f - <<EOF
   apiVersion: postgresql.cnpg.io/v1
   kind: Backup
   metadata:
     name: pre-cutover-$(date +%Y%m%d%H%M)
     namespace: authelia
   spec:
     cluster:
       name: authelia-cnpg-main
   ---
   apiVersion: postgresql.cnpg.io/v1
   kind: Backup
   metadata:
     name: pre-cutover-$(date +%Y%m%d%H%M)
     namespace: lldap
   spec:
     cluster:
       name: lldap-cnpg-main
   EOF
   kubectl get backups.postgresql.cnpg.io -A --sort-by=.metadata.creationTimestamp
   ```
3. Double-check that the `recovery.revision` values in `cluster-config-2027/kubernetes/apps/networking/{authelia,lldap}/app/helm-release.yaml` still match the live cluster's active backup revisions.

---

## Step 2: Backup TrueNAS VM Config & Take Cold ZFS Snapshot

1. Capture the current TrueNAS VM definition:
   ```bash
   cd /home/andrew/code/cluster-config-2027
   python3 ./scripts/truenas-vm-backup.py backup
   ```
2. **Gracefully shut down the `talos` VM** on TrueNAS (`192.168.1.80`) via TrueNAS UI or `midclt` so the disk is quiescent.
3. Take a ZFS snapshot of `main/talos-zvol`:
   ```bash
   ssh admin@192.168.1.80 "/usr/sbin/zfs snapshot main/talos-zvol@pre-ct5-migration-$(date +%Y%m%d)"
   ssh admin@192.168.1.80 "/usr/sbin/zfs list -t snapshot main/talos-zvol"
   ```

---

## Step 3: Boot Fresh Talos `v1.14.7` ISO on the `talos` VM

1. Attach the Talos `v1.14.7` Image Factory ISO (`metal-amd64.iso`) as a CDROM device on the `talos` VM in TrueNAS and ensure it boots from the ISO (or wipe the existing Talos disk partitions if needed so it enters maintenance mode).
2. Boot the VM and confirm via the TrueNAS VNC/SPICE console that Talos `v1.14.7` is in maintenance mode awaiting configuration at `192.168.1.81` (DHCP reservation or static maintenance IP).
   - *Note:* Once Talos installs to disk and reboots, remove/detach the ISO from the VM so subsequent reboots boot from the installed disk.

---

## Step 4: Bootstrap Fresh Cluster with ClusterTool 5.0.0

From `/home/andrew/code/cluster-config-2027`:

```bash
cd /home/andrew/code/cluster-config-2027
./clustertool talos apply
```

- Confirm when prompted to bootstrap the new cluster.
- ClusterTool will apply node config, bootstrap `control-1`, install CRDs (`kube-prometheus-stack`, `envoy-gateway`), install Cilium + CSR approver, wait for node readiness, and execute `bootstrap.steps` (`cluster-secrets`, `deploy-key`, `sops-age`, `cert-manager`, `clusterissuer`, `metallb`, `metallb-config`, `snapshot-controller`, `longhorn`, `volumeSnapshotClass.yaml`, `volsync`, `cloudnative-pg`, `plugin-barman-cloud`, `flux-operator`, `flux-instance`).
- *If interrupted:* Run `./clustertool talos apply` again; ClusterTool detects `.bootstrap-in-progress.json` and offers to resume.

---

## Step 5: Monitor Flux Reconciliation, VolSync Restores & CNPG Recovery

Point `KUBECONFIG` at the newly generated kubeconfig (check `~/.kube/config` or `talos/generated/`) and watch reconciliation:

```bash
kubectl -n flux-system get fluxinstances
kubectl -n flux-system get gitrepositories,kustomizations
kubectl get helmreleases -A
```

Monitor storage & database restores:

```bash
# Watch VolSync ReplicationDestinations (all 12 PVCs restoring from R2)
kubectl get replicationdestinations -A

# Watch CNPG clusters recovering from R2 via plugin-barman-cloud (PG 16)
kubectl get clusters.postgresql.cnpg.io -A
kubectl get objectstores.barmancloud.cnpg.io -A
kubectl get pods -n authelia -n lldap

# Watch Envoy Gateway & HTTPRoutes
kubectl get gateways,httproutes,securitypolicies,referencegrants -A
```

Resolve any Flux/HelmRelease reconciliation errors before moving on (e.g., `kubectl describe helmrelease <name> -n <ns>`).

---

## Step 6: Update Cloudflare Zero Trust Tunnel Targets (If Needed)

Based on the audit in Session 1 (`01-backup-audit.md`):
- Check the Envoy Gateway external `Service` name/namespace and LoadBalancer IP (`ENVOY_EXTERNAL_IP`):
  ```bash
  kubectl get svc -A | grep -i envoy
  ```
- If any Cloudflare Tunnel `7c39d6eb-5a0e-44f6-8a86-1c8e48b3ed5f` ingress rules pointed to `nginx-external.nginx-external.svc.cluster.local:443`, update them to point to the Envoy Gateway external Service DNS name (or `https://<ENVOY_EXTERNAL_IP>:443` with `noTLSVerify` / `originServerName` as appropriate).

---

## Exit Criteria
- [ ] Cold ZFS snapshot `main/talos-zvol@pre-ct5-migration-<YYYYMMDD>` exists on TrueNAS.
- [ ] Talos `v1.14.7` / Kubernetes `v1.37.3` node `k8s-control-1` is `Ready` and ISO is detached.
- [ ] `flux-instance` is `Ready` and all system + custom `HelmRelease`s are `Ready`.
- [ ] All 12 VolSync `ReplicationDestination`s completed their initial restore from R2.
- [ ] Both `authelia-cnpg-main` and `lldap-cnpg-main` completed recovery from R2 and are healthy on PostgreSQL 16.
- [ ] Cloudflare Tunnel routes point to Envoy Gateway.
- [ ] Mark Session 6 complete in [`README.md`](./README.md).
