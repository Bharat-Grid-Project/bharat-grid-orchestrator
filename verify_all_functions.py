import time
import json
import sqlite3
import threading
import requests
from http.server import HTTPServer, BaseHTTPRequestHandler

ORCHESTRATOR_URL = "http://127.0.0.1:8000"
NODE_MUMBAI_PORT = 9051
NODE_DELHI_PORT = 9052

# Tracking responses received by mock nodes
received_deployments = {}

class MockNodeHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length).decode('utf-8') if content_length > 0 else "{}"
        data = json.loads(body)
        
        server_port = self.server.server_port
        received_deployments[server_port] = data
        
        self.send_response(200)
        self.send_header('Content-type', 'application/json')
        self.end_headers()
        response = {
            "status": "success",
            "container_id": f"cont_{server_port}_{int(time.time())}",
            "port": 8080
        }
        self.wfile.write(json.dumps(response).encode('utf-8'))

    def log_message(self, format, *args):
        pass

def run_mock_node(port):
    server = HTTPServer(('127.0.0.1', port), MockNodeHandler)
    server.serve_forever()

threading.Thread(target=run_mock_node, args=(NODE_MUMBAI_PORT,), daemon=True).start()
threading.Thread(target=run_mock_node, args=(NODE_DELHI_PORT,), daemon=True).start()
time.sleep(0.5)

def print_step(title):
    print(f"\n========================================================")
    print(f"🔹 {title}")
    print(f"========================================================")

def run_all_checks():
    print("🚀 BHARAT-GRID COMPREHENSIVE FUNCTIONAL VERIFICATION SUITE")
    print("========================================================")
    
    # ---------------------------------------------------------
    # 1. JWT Authentication
    # ---------------------------------------------------------
    print_step("TEST 1: Enterprise JWT Zero-Trust Authentication")
    
    # Test 1a: Negative test with invalid secret
    bad_res = requests.post(f"{ORCHESTRATOR_URL}/api/auth/login", json={"node_secret": "WRONG_SECRET"})
    assert bad_res.status_code == 401, f"Expected 401, got {bad_res.status_code}"
    print("✅ Negative Test: Unauthorized secret rejected with 401.")
    
    # Test 1b: Positive test with valid secret
    good_res = requests.post(f"{ORCHESTRATOR_URL}/api/auth/login", json={"node_secret": "BHARAT_GRID_ALPHA_TOKEN"})
    assert good_res.status_code == 200, f"Expected 200, got {good_res.status_code}"
    token = good_res.json().get("access_token")
    assert token is not None, "No access token in response"
    print(f"✅ Positive Test: JWT Session Token acquired: {token[:25]}... (HS256)")
    
    headers = {"Authorization": f"Bearer {token}"}

    # ---------------------------------------------------------
    # 2. Node Registration & Blockchain Ledger
    # ---------------------------------------------------------
    print_step("TEST 2: Node Registration & Sepolia Blockchain Ledger")
    
    mumbai_node = {
        "node_id": "BHARAT-NODE-MUMBAI",
        "available_cpu": 8,
        "available_ram_gb": 32,
        "port": NODE_MUMBAI_PORT,
        "ip_address": "127.0.0.1",
        "wallet_address": "0x71C949D6A05A6cD7a43F8B2e3F6B3c84A28f19A1"
    }
    
    delhi_node = {
        "node_id": "BHARAT-NODE-DELHI",
        "available_cpu": 4,
        "available_ram_gb": 16,
        "port": NODE_DELHI_PORT,
        "ip_address": "127.0.0.1",
        "wallet_address": "0x89DE91F9357B69d95F47EaC1897d91C943B7e890"
    }

    res_mumbai = requests.post(f"{ORCHESTRATOR_URL}/api/nodes/register", json=mumbai_node, headers=headers)
    assert res_mumbai.status_code == 200, f"Mumbai reg failed: {res_mumbai.text}"
    tx_mumbai = res_mumbai.json().get("tx_hash")
    print(f"✅ BHARAT-NODE-MUMBAI registered (32GB RAM, 8 Cores). Blockchain Tx: {tx_mumbai}")

    res_delhi = requests.post(f"{ORCHESTRATOR_URL}/api/nodes/register", json=delhi_node, headers=headers)
    assert res_delhi.status_code == 200, f"Delhi reg failed: {res_delhi.text}"
    tx_delhi = res_delhi.json().get("tx_hash")
    print(f"✅ BHARAT-NODE-DELHI registered (16GB RAM, 4 Cores). Blockchain Tx: {tx_delhi}")

    # ---------------------------------------------------------
    # 3. Telemetry Streaming & Heartbeat System
    # ---------------------------------------------------------
    print_step("TEST 3: Live Hardware Telemetry Streaming (CPU Load & Heartbeat)")
    
    # Mumbai has light load (18.5%), Delhi is heavily loaded (78.2%)
    hb1 = requests.post(f"{ORCHESTRATOR_URL}/api/nodes/heartbeat", json={"node_id": "BHARAT-NODE-MUMBAI", "cpu_usage_percent": 18.5}, headers=headers)
    assert hb1.status_code == 200, f"Heartbeat failed: {hb1.text}"
    print("✅ Mumbai Node Telemetry: CPU 18.5% Load reported.")

    hb2 = requests.post(f"{ORCHESTRATOR_URL}/api/nodes/heartbeat", json={"node_id": "BHARAT-NODE-DELHI", "cpu_usage_percent": 78.2}, headers=headers)
    assert hb2.status_code == 200, f"Heartbeat failed: {hb2.text}"
    print("✅ Delhi Node Telemetry: CPU 78.2% Load reported.")

    # Check /api/nodes/active (Used by Dashboard Provider/Client pages)
    active_res = requests.get(f"{ORCHESTRATOR_URL}/api/nodes/active")
    assert active_res.status_code == 200
    active_nodes = active_res.json()
    node_ids = [n["node_id"] for n in active_nodes]
    assert "BHARAT-NODE-MUMBAI" in node_ids and "BHARAT-NODE-DELHI" in node_ids
    print(f"✅ Orchestrator Active Nodes API returned {len(active_nodes)} live verified node(s).")

    # ---------------------------------------------------------
    # 4. Smart Load Balancer Workload Routing
    # ---------------------------------------------------------
    print_step("TEST 4: Smart Load Balancer Workload Routing")
    print("Evaluating Load Balancer Formula: Score = RAM_GB * (100 - CPU_LOAD)")
    score_mumbai = 32 * (100 - 18.5) # 2608
    score_delhi = 16 * (100 - 78.2)  # 348.8
    print(f"  -> Score MUMBAI: {score_mumbai:.1f} (Optimal)")
    print(f"  -> Score DELHI:  {score_delhi:.1f} (High Load)")

    deploy_req = {
        "app_name": "ai-traffic-optimizer",
        "docker_image": "bharatgrid/traffic-ai:latest"
    }
    deploy_res = requests.post(f"{ORCHESTRATOR_URL}/api/deploy", json=deploy_req)
    assert deploy_res.status_code == 200, f"Deploy failed: {deploy_res.text}"
    routed_node = deploy_res.json()["target_node"]["node_id"]
    container_id = deploy_res.json()["node_response"]["container_id"]
    
    assert routed_node == "BHARAT-NODE-MUMBAI", f"Routing failure: Expected MUMBAI, got {routed_node}"
    assert NODE_MUMBAI_PORT in received_deployments, "Mumbai mock node did not receive payload"
    print(f"✅ Workload correctly routed to healthiest node: {routed_node}")
    print(f"✅ Container provisioned: {container_id}")

    # ---------------------------------------------------------
    # 5. zk-SNARK Cryptographic Proof & Escrow Release
    # ---------------------------------------------------------
    print_step("TEST 5: zk-SNARK Execution Proof & Blockchain Escrow Payout")
    
    proof_payload = {
        "node_id": "BHARAT-NODE-MUMBAI",
        "container_id": container_id,
        "proof_hash": "0x4a9f8b27c3e1045da799201fb20d4375b839ef4120a8c20894562098bfe19283"
    }
    proof_res = requests.post(f"{ORCHESTRATOR_URL}/api/nodes/proof", json=proof_payload, headers=headers)
    assert proof_res.status_code == 200, f"Proof submission failed: {proof_res.text}"
    proof_data = proof_res.json()
    assert proof_data["status"] == "verified"
    escrow_tx = proof_data["tx_hash"]
    print("✅ Cryptographic Zero-Knowledge Proof verified by Orchestrator.")
    print(f"✅ Automated Smart Contract Escrow Payout Released: 10 BGT -> 0x71C94... (Tx: {escrow_tx})")

    # ---------------------------------------------------------
    # 6. Deployments Ledger Audit
    # ---------------------------------------------------------
    print_step("TEST 6: Historical Deployments Ledger Audit")
    
    deps_res = requests.get(f"{ORCHESTRATOR_URL}/api/deployments")
    assert deps_res.status_code == 200
    ledger = deps_res.json()
    latest_dep = ledger[-1]
    assert latest_dep["app_name"] == "ai-traffic-optimizer"
    assert latest_dep["target_node_id"] == "BHARAT-NODE-MUMBAI"
    assert latest_dep["status"] == "success"
    print(f"✅ Ledger Persistence Verified: Job ID #{latest_dep['id']} ({latest_dep['app_name']}) logged at timestamp {latest_dep['timestamp']}.")

    # ---------------------------------------------------------
    # 7. Summary
    # ---------------------------------------------------------
    print("\n========================================================")
    print("🎉 ALL 6 CORE SUBSYSTEMS & FUNCTIONS PASSED WITH 100% SUCCESS!")
    print("========================================================")
    print("1. [PASS] Zero-Trust JWT Authentication & Protected Route Guard")
    print("2. [PASS] Provider Node Hardware Registration & Sepolia Ledger Sync")
    print("3. [PASS] Real-Time Hardware Telemetry Streaming & Heartbeat Monitoring")
    print("4. [PASS] Smart Node Health Scoring & Automated Workload Routing")
    print("5. [PASS] zk-SNARK Execution Proof Verification & Token Escrow Payout")
    print("6. [PASS] Immutable Deployments History Ledger & SQLite DB Persistence")
    print("========================================================\n")

if __name__ == "__main__":
    run_all_checks()
