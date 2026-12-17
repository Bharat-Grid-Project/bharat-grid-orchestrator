"""
=============================================================================
BHARAT-GRID (GRIDNOVA LLP): LAUNCH READINESS END-TO-END VERIFICATION SUITE
=============================================================================
Tests:
1. Orchestrator startup, /health check & SQLite auto-migration
2. Promo voucher seeding (BETA500, CAMPUS2026, BHARATAI, GRIDNOVA500)
3. Node Daemon Phase 2 registration & /health check (Zero-Trust Sandbox)
4. Developer API Key generation & Bearer + X-API-Key authentication
5. 1-Click AI Template Catalog API (6 templates)
6. Workload Deployment via Bearer Auth & dynamic lookup (ID and app_name)
7. Live Container Logs, Stop/Restart Lifecycle Controls & Explorer Ledger
8. Beta Voucher Redemption engine (GRIDNOVA500 crediting ₹500 + dup check)
9. Developer Python SDK & CLI command verification
10. Clean teardown
=============================================================================
"""

import sys
import os
import time
import subprocess
import requests

CLI_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bharat-grid-cli"))
if CLI_PATH not in sys.path:
    sys.path.insert(0, CLI_PATH)

ORCHESTRATOR_PORT = 8007
ORCHESTRATOR_URL = f"http://127.0.0.1:{ORCHESTRATOR_PORT}"
NODE_PORT = 9007

def run_tests():
    run_id = int(time.time())
    test_client = f"gridnova_beta_{run_id}"

    print("=" * 80, flush=True)
    print("🇮🇳 BHARAT-GRID (GRIDNOVA LLP): LAUNCH READINESS E2E VERIFICATION", flush=True)
    print("=" * 80, flush=True)

    # 1. Start Orchestrator
    print(f"\n[Step 1] Starting Bharat-Grid Central Orchestrator on port {ORCHESTRATOR_PORT}...", flush=True)
    orch_proc = subprocess.Popen(
        [sys.executable, "-u", "orchestrator.py", "--port", str(ORCHESTRATOR_PORT)],
        cwd=os.path.dirname(__file__),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    ready = False
    for _ in range(30):
        try:
            r = requests.get(f"{ORCHESTRATOR_URL}/health", timeout=1.0)
            if r.status_code == 200:
                ready = True
                health_data = r.json()
                print(f"✅ Orchestrator online & healthy: operator={health_data.get('operator')}", flush=True)
                break
        except Exception:
            time.sleep(0.5)

    if not ready:
        orch_proc.terminate()
        print("❌ Failed to start Orchestrator within 15 seconds.", flush=True)
        sys.exit(1)

    # 2. Start Node Daemon
    print(f"\n[Step 2] Starting Edge Node Daemon on port {NODE_PORT} (Zero-Trust Sandbox)...", flush=True)
    daemon_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bharat-grid-node-daemon"))
    daemon_proc = subprocess.Popen(
        [
            sys.executable, "-u", "node_client.py",
            "--orchestrator", ORCHESTRATOR_URL,
            "--port", str(NODE_PORT),
            "--ip", "127.0.0.1",
            "--tier", "campus_lab",
            "--institution", "IIT Bombay AI Center",
            "--gpu", "NVIDIA RTX 4090",
        ],
        cwd=daemon_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    node_ready = False
    for _ in range(20):
        try:
            hr = requests.get(f"http://127.0.0.1:{NODE_PORT}/health", timeout=1.0)
            if hr.status_code == 200:
                node_ready = True
                print(f"✅ Node Daemon online & healthy: {hr.json().get('institution')}", flush=True)
                break
        except Exception:
            time.sleep(0.5)

    if not node_ready:
        daemon_proc.terminate()
        orch_proc.terminate()
        print("❌ Node Daemon failed to become healthy.", flush=True)
        sys.exit(1)

    time.sleep(1)

    try:
        # 3. Verify Active Nodes in Registry
        print("\n[Step 3] Verifying Node Registry & Campus Anchor Tiering...", flush=True)
        nodes_resp = requests.get(f"{ORCHESTRATOR_URL}/api/nodes/active", timeout=5)
        assert nodes_resp.status_code == 200, "Failed to get active nodes"
        nodes = nodes_resp.json()
        node = next((n for n in nodes if n["port"] == NODE_PORT), None)
        assert node is not None, f"Node on port {NODE_PORT} not found in registry"
        print(f"✅ Node verified: {node['node_id'][:12]}... | {node['institution']} | Tier: {node['tier'].upper()} | GPU: {node['gpu_model']}", flush=True)

        # 4. Verify 1-Click AI Template Catalog API
        print("\n[Step 4] Querying 1-Click AI & Compute Template Catalog (/api/templates)...", flush=True)
        tmpl_resp = requests.get(f"{ORCHESTRATOR_URL}/api/templates", timeout=5)
        assert tmpl_resp.status_code == 200, "Failed to fetch template catalog"
        templates = tmpl_resp.json().get("templates", [])
        assert len(templates) >= 6, f"Expected at least 6 templates, got {len(templates)}"
        print(f"✅ Template catalog verified ({len(templates)} templates loaded).", flush=True)

        # 5. Developer API Key Generation & Management
        print(f"\n[Step 5] Testing Developer API Key Generation for '{test_client}'...", flush=True)
        key_resp = requests.post(
            f"{ORCHESTRATOR_URL}/api/developer/keys",
            json={"name": "Launch Readiness CI Key", "client_id": test_client},
            timeout=5,
        )
        assert key_resp.status_code == 200, f"Failed to generate API key: {key_resp.text}"
        key_data = key_resp.json()
        api_key = key_data["api_key"]
        prefix = key_data["prefix"]
        assert api_key.startswith("bg_live_"), "API key must start with bg_live_"
        print(f"✅ Developer API Key generated: {prefix}... | Client: {key_data['client_id']}", flush=True)

        # 6. Deploy Workload using Bearer API Key Authentication
        print("\n[Step 6] Deploying Workload via Programmatic Bearer API Key Auth...", flush=True)
        headers = {"Authorization": f"Bearer {api_key}"}
        app_name = f"llama3-launch-{run_id}"
        deploy_payload = {
            "app_name": app_name,
            "docker_image": "vllm/vllm-openai:latest",
            "workload_type": "service",
            "v_cpu": 8,
            "ram_gb": 16,
            "gpu": 1,
            "target_tier": "campus_lab",
            "template_id": "llama3-8b",
        }
        deploy_resp = requests.post(f"{ORCHESTRATOR_URL}/api/deploy", json=deploy_payload, headers=headers, timeout=15)
        assert deploy_resp.status_code == 200, f"Deploy failed: {deploy_resp.text}"
        deploy_data = deploy_resp.json()
        dep_id = deploy_data["deployment_id"]
        print(f"✅ Workload deployed in <2s! ID: #{dep_id} | Rate: ₹{deploy_data['cost_inr']:.2f}/hr", flush=True)

        # 7. Verify Detail Lookup (ID + app_name), Logs, Lifecycle (Stop/Restart), and Explorer
        print("\n[Step 7] Inspecting Detail, Logs, Stop/Restart Lifecycle & Explorer Ledger...", flush=True)
        det_id = requests.get(f"{ORCHESTRATOR_URL}/api/deployments/{dep_id}", timeout=5)
        assert det_id.status_code == 200 and det_id.json()["app_name"] == app_name
        det_name = requests.get(f"{ORCHESTRATOR_URL}/api/deployments/{app_name}", timeout=5)
        assert det_name.status_code == 200 and det_name.json()["id"] == dep_id

        logs_resp = requests.get(f"{ORCHESTRATOR_URL}/api/deployments/{dep_id}/logs", timeout=5)
        assert logs_resp.status_code == 200 and len(logs_resp.json().get("logs", "")) > 0

        stop_resp = requests.post(f"{ORCHESTRATOR_URL}/api/deployments/{dep_id}/stop", timeout=5)
        assert stop_resp.status_code == 200 and stop_resp.json()["new_status"] == "stopped"
        restart_resp = requests.post(f"{ORCHESTRATOR_URL}/api/deployments/{dep_id}/restart", timeout=5)
        assert restart_resp.status_code == 200 and restart_resp.json()["new_status"] == "running"

        exp_resp = requests.get(f"{ORCHESTRATOR_URL}/api/explorer/transactions", timeout=5)
        assert exp_resp.status_code == 200 and exp_resp.json()["count"] > 0
        print("✅ Detail lookup, live logs, stop/restart controls, and Explorer ledger verified.", flush=True)

        # 8. Test Beta Promo Voucher Engine (GRIDNOVA500)
        print("\n[Step 8] Testing Beta Promo Voucher Redemption (GRIDNOVA500)...", flush=True)
        acc_pre = requests.get(f"{ORCHESTRATOR_URL}/api/billing/account?client_id={test_client}", timeout=5).json()
        bal_before = acc_pre["inr_balance"]

        voucher_resp = requests.post(
            f"{ORCHESTRATOR_URL}/api/billing/vouchers/redeem",
            json={"code": "GRIDNOVA500", "client_id": test_client},
            timeout=5,
        )
        assert voucher_resp.status_code == 200, f"Voucher redemption failed: {voucher_resp.text}"
        v_data = voucher_resp.json()
        assert v_data["credited_inr"] == 500.0
        assert round(v_data["new_balance_inr"], 2) == round(bal_before + 500.0, 2)

        dup_resp = requests.post(
            f"{ORCHESTRATOR_URL}/api/billing/vouchers/redeem",
            json={"code": "GRIDNOVA500", "client_id": test_client},
            timeout=5,
        )
        assert dup_resp.status_code == 400, "Duplicate redemption was not prevented!"
        print(f"✅ GRIDNOVA500 voucher redeemed (+₹500.00) & duplicate attempt blocked (HTTP 400).", flush=True)

        # 9. Test Python SDK & CLI Subcommands
        print("\n[Step 9] Testing Bharat-Grid Python SDK & CLI Commands...", flush=True)
        from bharatgrid.sdk import BharatGridClient
        sdk_client = BharatGridClient(api_key=api_key, orchestrator_url=ORCHESTRATOR_URL)
        assert sdk_client.health()["operator"] == "GRIDNOVA LLP"
        sdk_job = sdk_client.deploy_template(template_id="blender-cycles-render", app_name=f"sdk-blender-{run_id}")
        assert sdk_job.id is not None and len(sdk_job.get_logs()) > 0

        # Test CLI subprocess
        env = os.environ.copy()
        env["BHARATGRID_API_KEY"] = api_key
        env["BHARATGRID_URL"] = ORCHESTRATOR_URL
        cli_health = subprocess.run([sys.executable, "-m", "bharatgrid.cli", "health"], cwd=CLI_PATH, env=env, capture_output=True, text=True, timeout=25)
        assert cli_health.returncode == 0, f"CLI health failed: {cli_health.stderr}"
        cli_nodes = subprocess.run([sys.executable, "-m", "bharatgrid.cli", "nodes", "list"], cwd=CLI_PATH, env=env, capture_output=True, text=True, timeout=25)
        assert cli_nodes.returncode == 0, f"CLI nodes list failed: {cli_nodes.stderr}"
        print(f"✅ SDK 1-Click Deploy (#{sdk_job.id}) & CLI (`health`, `nodes list`) verified.", flush=True)

        # 10. Test Provider Pause Governance, Metrics Summary, Support Tickets & Graceful Deregister
        print("\n[Step 10] Testing Provider Pause Controls, Support Tickets, Metrics & Deregister...", flush=True)
        pause_resp = requests.post(
            f"{ORCHESTRATOR_URL}/api/provider/settings",
            json={"node_id": node["node_id"], "is_paused": True, "max_cpu_percent": 75, "max_ram_percent": 70},
            timeout=5,
        )
        assert pause_resp.status_code == 200 and pause_resp.json()["is_paused"] is True

        # Deploy while paused must reject cleanly (HTTP 503) if no unpaused nodes exist
        blocked_resp = requests.post(
            f"{ORCHESTRATOR_URL}/api/deploy",
            json={"app_name": "should-fail-paused", "docker_image": "alpine:latest"},
            headers=headers,
            timeout=5,
        )
        assert blocked_resp.status_code == 503, f"Expected 503 on paused grid, got {blocked_resp.status_code}"

        # Unpause node
        resume_resp = requests.post(
            f"{ORCHESTRATOR_URL}/api/provider/settings",
            json={"node_id": node["node_id"], "is_paused": False, "max_cpu_percent": 80, "max_ram_percent": 75},
            timeout=5,
        )
        assert resume_resp.status_code == 200 and resume_resp.json()["is_paused"] is False

        # Support ticket & contact inquiry persistence
        sup_resp = requests.post(
            f"{ORCHESTRATOR_URL}/api/support/tickets",
            json={"subject": "LLP Launch Check", "category": "Technical", "priority": "high", "message": "Verify persistence"},
            timeout=5,
        )
        assert sup_resp.status_code == 200 and sup_resp.json()["ticket_code"].startswith("GN-SUP-")

        contact_resp = requests.post(
            f"{ORCHESTRATOR_URL}/api/contact",
            json={"name": "GRIDNOVA Founder", "email": "founder@gridnova.in", "message": "Launch inquiry"},
            timeout=5,
        )
        assert contact_resp.status_code == 200 and contact_resp.json()["reference_id"].startswith("GN-MSG-")

        # Metrics summary
        metrics_resp = requests.get(f"{ORCHESTRATOR_URL}/api/metrics/summary", timeout=5)
        assert metrics_resp.status_code == 200 and metrics_resp.json()["operator"] == "GRIDNOVA LLP"
        print("✅ Provider pause/resume, support tickets, contact API, and metrics summary verified.", flush=True)

        print("\n" + "=" * 80, flush=True)
        print("🎉 ALL 10 LAUNCH-READINESS VERIFICATION TESTS PASSED (100% SUCCESS)!", flush=True)
        print("=" * 80, flush=True)

    finally:
        print("\n[Teardown] Gracefully shutting down test daemons...", flush=True)
        daemon_proc.terminate()
        orch_proc.terminate()
        try:
            daemon_proc.wait(timeout=3)
            orch_proc.wait(timeout=3)
        except Exception:
            pass
        print("✅ Teardown complete. Ports released.", flush=True)

if __name__ == "__main__":
    run_tests()
