#!/usr/bin/env python3
"""
Major Version Upgrade Investigator for TrueCharts & Flux (cluster-config-2027)

Parses Renovate upgrade strings (e.g. "chore(flux): update image blocky 25.0.0 → 26.0.0"),
inspects git diffs in code/truecharts-org/truecharts between the two versions, validates local manifests
against the new schema, and tests helm template rendering.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import yaml
except ImportError as err:
    sys.exit(f"Missing dependency: {err}\nInstall via: pip install pyyaml jsonschema requests")

RESET = "\033[0m"
BOLD = "\033[1m"
GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
CYAN = "\033[36m"
GRAY = "\033[90m"

REPO_ROOT = Path(__file__).resolve().parent.parent
TRUECHARTS_REPO = Path("/home/andrew/code/truecharts-org/truecharts")
SECRETS_FILE = REPO_ROOT / "kubernetes" / "config" / "cluster-secrets.sops.yaml"


def parse_upgrade_string(text):
    pattern = r'(?:update\s+(?:image\s+|chart\s+)?|)([a-zA-Z0-9_\-]+)\s+v?([0-9\.]+)\s*(?:→|->|\sto\s|\s+)\s*v?([0-9\.]+)'
    m = re.search(pattern, text)
    if m:
        return m.group(1), m.group(2), m.group(3)
    return None, None, None


def find_chart_dir_in_truecharts(chart_name):
    for train in ["stable", "incubator", "dependency", "library"]:
        p = TRUECHARTS_REPO / "charts" / train / chart_name
        if p.is_dir():
            return p, train
    return None, None


def find_commits_for_versions(chart_rel_path, old_version, new_version):
    chart_yaml_path = f"{chart_rel_path}/Chart.yaml"
    cmd = ["git", "-C", str(TRUECHARTS_REPO), "log", "--format=%H %s", "--", chart_yaml_path]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    commits = res.stdout.strip().splitlines()

    old_commit = None
    new_commit = None

    for line in commits:
        if not line:
            continue
        h, _ = line.split(" ", 1)
        cmd_show = ["git", "-C", str(TRUECHARTS_REPO), "show", f"{h}:{chart_yaml_path}"]
        res_show = subprocess.run(cmd_show, capture_output=True, text=True)
        if res_show.returncode == 0:
            m = re.search(r'^version:\s*([0-9\.]+)', res_show.stdout, re.M)
            if m:
                v = m.group(1).strip()
                if v == old_version and not old_commit:
                    old_commit = h
                if v == new_version and not new_commit:
                    new_commit = h

    if not new_commit:
        head_chart = TRUECHARTS_REPO / chart_yaml_path
        if head_chart.is_file():
            with open(head_chart, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
                if data and str(data.get("version")) == new_version:
                    new_commit = "HEAD"

    return old_commit, new_commit


def get_chart_info_at_commit(chart_rel_path, commit):
    chart_yaml_path = f"{chart_rel_path}/Chart.yaml"
    if not commit:
        head_chart = TRUECHARTS_REPO / chart_yaml_path
        if head_chart.is_file():
            with open(head_chart, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}
    cmd_show = ["git", "-C", str(TRUECHARTS_REPO), "show", f"{commit}:{chart_yaml_path}"]
    res_show = subprocess.run(cmd_show, capture_output=True, text=True)
    if res_show.returncode == 0:
        try:
            return yaml.safe_load(res_show.stdout) or {}
        except Exception:
            return {}
    return {}


def get_common_version(chart_data):
    for dep in chart_data.get("dependencies", []) or []:
        if isinstance(dep, dict) and dep.get("name") == "common":
            return str(dep.get("version", ""))
    return None


def load_cluster_secrets():
    """Loads kubernetes/config/cluster-secrets.sops.yaml (stringData/data) and enforces decrypted state."""
    if not SECRETS_FILE.exists():
        sys.exit(f"{RED}Error:{RESET} {SECRETS_FILE} not found.")

    content = SECRETS_FILE.read_text(encoding="utf-8")
    if "ENC[AES256_GCM" in content or "\nsops:" in content:
        sys.exit(
            f"{RED}Error:{RESET} {SECRETS_FILE.relative_to(REPO_ROOT)} is encrypted with SOPS.\n"
            f"Please decrypt first by running:\n"
            f"  {BOLD}{CYAN}./clustertool decrypt{RESET}\n"
            f"Remember to run {BOLD}{CYAN}./clustertool encrypt{RESET} when finished."
        )

    parsed = yaml.safe_load(content)
    if not isinstance(parsed, dict):
        sys.exit(f"{RED}Error:{RESET} Failed to parse {SECRETS_FILE} as a Kubernetes Secret.")
    data = parsed.get("stringData") or parsed.get("data") or {}
    if not isinstance(data, dict):
        sys.exit(f"{RED}Error:{RESET} Expected stringData/data map in {SECRETS_FILE}.")
    return {str(k): str(v) for k, v in data.items() if v is not None}


def substitute_env_vars(data, env_vars):
    if isinstance(data, str):
        return re.sub(r"\$\{([^}]+)\}", lambda m: env_vars.get(m.group(1), m.group(0)), data)
    elif isinstance(data, dict):
        return {k: substitute_env_vars(v, env_vars) for k, v in data.items()}
    elif isinstance(data, list):
        return [substitute_env_vars(elem, env_vars) for elem in data]
    return data


def find_local_manifest(chart_name):
    manifests = list(REPO_ROOT.glob("kubernetes/apps/**/helm-release.yaml"))
    for m in manifests:
        try:
            with open(m, "r", encoding="utf-8") as f:
                docs = list(yaml.safe_load_all(f))
            for doc in docs:
                if not isinstance(doc, dict) or doc.get("kind") != "HelmRelease":
                    continue
                c_name = doc.get("spec", {}).get("chart", {}).get("spec", {}).get("chart")
                if c_name == chart_name:
                    return m, doc
        except Exception:
            continue
    return None, None


def main():
    parser = argparse.ArgumentParser(
        description="Investigate a Renovate major version upgrade for TrueCharts/Flux.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  %(prog)s "chore(flux): update image blocky 25.0.0 → 26.0.0"
  %(prog)s blocky 25.0.0 26.0.0
  %(prog)s "chore(flux): update image plex 24.0.2 → 25.0.0" --apply
""",
    )
    parser.add_argument("upgrade_input", nargs="*", help="Renovate commit/PR string or 'chart old new'")
    parser.add_argument("--chart", help="Chart name")
    parser.add_argument("--old", help="Old chart version")
    parser.add_argument("--new", help="New chart version")
    parser.add_argument("--apply", action="store_true", help="Apply the version bump and schema header if valid")
    args = parser.parse_args()

    full_input = " ".join(args.upgrade_input).strip()
    chart, old_ver, new_ver = args.chart, args.old, args.new

    if full_input:
        c, o, n = parse_upgrade_string(full_input)
        if c and o and n:
            chart, old_ver, new_ver = c, o, n

    if not (chart and old_ver and new_ver):
        sys.exit(f"{RED}Error:{RESET} Could not parse chart, old version, and new version from input.")

    env_vars = load_cluster_secrets()

    print(f"\n{BOLD}{CYAN}=== Investigating Major Version Upgrade ==={RESET}")
    print(f"Chart:       {BOLD}{chart}{RESET}")
    print(f"Upgrade:     {YELLOW}{old_ver}{RESET} → {GREEN}{new_ver}{RESET}")
    print("=" * 60)

    chart_dir, train = find_chart_dir_in_truecharts(chart)
    if not chart_dir:
        sys.exit(f"{RED}Error:{RESET} Chart '{chart}' not found in {TRUECHARTS_REPO}/charts/")

    rel_chart_path = f"charts/{train}/{chart}"
    print(f"{GRAY}Found chart in TrueCharts repo:{RESET} {rel_chart_path}")

    old_commit, new_commit = find_commits_for_versions(rel_chart_path, old_ver, new_ver)
    if not old_commit:
        print(f"{YELLOW}Warning:{RESET} Could not find exact commit for version {old_ver}.")
    if not new_commit:
        new_commit = "HEAD"

    old_chart_data = get_chart_info_at_commit(rel_chart_path, old_commit) if old_commit else {}
    new_chart_data = get_chart_info_at_commit(rel_chart_path, new_commit)
    old_common_ver = get_common_version(old_chart_data)
    new_common_ver = get_common_version(new_chart_data)
    if old_common_ver or new_common_ver:
        print(f"Common Lib:  {YELLOW}{old_common_ver or 'unknown'}{RESET} → {GREEN}{new_common_ver or 'unknown'}{RESET}")

    if old_commit and new_commit:
        print(f"\n{BOLD}1. Dependency & App Changes (Chart.yaml):{RESET}")
        res_diff = subprocess.run(
            ["git", "-C", str(TRUECHARTS_REPO), "diff", old_commit, new_commit, "--", f"{rel_chart_path}/Chart.yaml"],
            capture_output=True, text=True,
        )
        for line in res_diff.stdout.splitlines():
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
                color = GREEN if line.startswith("+") else RED
                print(f"  {color}{line}{RESET}")

        print(f"\n{BOLD}2. Configuration & Default Changes (values.yaml):{RESET}")
        res_vdiff = subprocess.run(
            ["git", "-C", str(TRUECHARTS_REPO), "diff", old_commit, new_commit, "--", f"{rel_chart_path}/values.yaml"],
            capture_output=True, text=True,
        )
        vdiff_lines = [l for l in res_vdiff.stdout.splitlines() if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
        if vdiff_lines:
            for l in vdiff_lines[:25]:
                color = GREEN if l.startswith("+") else RED
                print(f"  {color}{l}{RESET}")
            if len(vdiff_lines) > 25:
                print(f"  {GRAY}... ({len(vdiff_lines) - 25} more lines modified){RESET}")
        else:
            print("  No direct changes in values.yaml defaults.")

        print(f"\n{BOLD}3. Git Commit History between {old_ver} and {new_ver}:{RESET}")
        res_log = subprocess.run(
            ["git", "-C", str(TRUECHARTS_REPO), "log", "--oneline", f"{old_commit}..{new_commit}", "--", rel_chart_path],
            capture_output=True, text=True,
        )
        commits_in_range = res_log.stdout.strip().splitlines()
        for c in commits_in_range[:10]:
            print(f"  {GRAY}•{RESET} {c}")
        if len(commits_in_range) > 10:
            print(f"  {GRAY}... ({len(commits_in_range) - 10} more commits){RESET}")

    print(f"\n{BOLD}4. Local Deployment Analysis:{RESET}")
    local_manifest, doc = find_local_manifest(chart)
    if not local_manifest:
        print(f"{YELLOW}Warning:{RESET} Could not find local HelmRelease for chart '{chart}'.")
        return 0

    print(f"  Manifest: {CYAN}{local_manifest.relative_to(REPO_ROOT)}{RESET}")
    values = doc.get("spec", {}).get("values") or {}

    target_schema_ver = new_common_ver or "32.9.0"
    print(f"\n{BOLD}5. Schema Validation ({new_ver}, common {target_schema_ver}):{RESET}")
    val_script = REPO_ROOT / "scripts" / "validate-schemas.py"
    res_val = subprocess.run(
        [sys.executable, str(val_script), str(local_manifest), "--version", target_schema_ver, "--quiet"],
        capture_output=True, text=True,
    )
    if res_val.returncode == 0:
        print(f"  {GREEN}✔ Schema validation passed!{RESET}")
    else:
        print(f"  {RED}✖ Schema validation failed:{RESET}")
        if res_val.stdout.strip():
            print(res_val.stdout)

    print(f"\n{BOLD}6. Helm Template Rendering Verification:{RESET}")
    with tempfile.TemporaryDirectory() as tmpdir:
        chart_dest = Path(tmpdir) / chart
        res_pull = subprocess.run(
            ["helm", "pull", f"oci://oci.trueforge.org/truecharts/{chart}", "--version", new_ver, "--untar", "--untardir", tmpdir],
            capture_output=True, text=True,
        )
        if res_pull.returncode != 0:
            print(f"  {YELLOW}Notice:{RESET} Could not pull chart from OCI. Checking local chart...")
            chart_dest = chart_dir

        val_file = Path(tmpdir) / "values.yaml"
        with open(val_file, "w", encoding="utf-8") as f:
            yaml.dump(substitute_env_vars(values, env_vars), f)

        cmd_template = [
            "helm", "template", chart, str(chart_dest),
            "-f", str(val_file),
            "--kube-version", "1.37.0",
            "--api-versions", "barmancloud.cnpg.io/v1/ObjectStore",
            "--api-versions", "gateway.networking.k8s.io/v1/HTTPRoute",
            "--api-versions", "gateway.envoyproxy.io/v1alpha1/SecurityPolicy",
        ]
        res_template = subprocess.run(cmd_template, capture_output=True, text=True)
        if res_template.returncode == 0:
            print(f"  {GREEN}✔ Helm template succeeded!{RESET}")
            safe_to_apply = True
        else:
            print(f"  {RED}✖ Helm template failed:{RESET}\n{res_template.stderr.strip()}")
            safe_to_apply = False

    print("\n" + "=" * 60)
    print(f"{BOLD}Upgrade Summary & Recommendation:{RESET}")
    if safe_to_apply and res_val.returncode == 0:
        print(f"  Status: {GREEN}{BOLD}SAFE TO UPGRADE{RESET}")
        if args.apply:
            content = local_manifest.read_text(encoding="utf-8")
            content = re.sub(r'version:\s*' + re.escape(old_ver), f"version: {new_ver}", content)
            schema_header = f"# yaml-language-server: $schema=https://truecharts.org/schemas/helm-release/{target_schema_ver}.schema.json"
            if "yaml-language-server: $schema" not in content:
                content = f"---\n{schema_header}\n" + content.lstrip("-\n")
            else:
                content = re.sub(
                    r"#\s*yaml-language-server:\s*\$schema=https://truecharts\.org/schemas/helm-release/[0-9\.]+\.schema\.json",
                    schema_header,
                    content,
                )
            local_manifest.write_text(content, encoding="utf-8")
            print(f"{GREEN}✔ Updated {local_manifest.relative_to(REPO_ROOT)} to {new_ver}!{RESET}")
    else:
        print(f"  Status: {RED}{BOLD}MANUAL ADJUSTMENT REQUIRED{RESET}")
    print("=" * 60 + "\n")
    return 0 if (safe_to_apply and res_val.returncode == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
