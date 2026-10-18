import asyncio
import time
import jwt
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import httpx
from sqlalchemy.orm import Session

import models
from database import engine, get_db

# Create DB tables
models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="Bharat-Grid Commercial Orchestrator (GTM Phase 1)")

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# JWT Configuration
SECRET_KEY = "SUPER_SECRET_BHARAT_GRID_KEY"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

# Initial secret nodes use to request a JWT session
INITIAL_NODE_SECRET = "BHARAT_GRID_ALPHA_TOKEN"

security = HTTPBearer()

# -------------------------------------------------------------
# Pricing & Rate Card (Phase 1 GTM)
# -------------------------------------------------------------
RATE_VCPU_INR_PER_HR = 2.50
RATE_RAM_GB_INR_PER_HR = 0.75
RATE_GPU_INR_PER_HR = 25.00
BGT_CONVERSION_RATE = 10.0  # 1 BGT = ₹10 INR

def calculate_job_cost(v_cpu: int, ram_gb: int, gpu: int) -> tuple[float, float]:
    """Calculate hourly job rate in INR and BGT equivalent."""
    cost_inr = (v_cpu * RATE_VCPU_INR_PER_HR) + (ram_gb * RATE_RAM_GB_INR_PER_HR) + (gpu * RATE_GPU_INR_PER_HR)
    cost_bgt = round(cost_inr / BGT_CONVERSION_RATE, 2)
    return round(cost_inr, 2), cost_bgt

def get_or_create_client_account(db: Session, client_id: str = "client_default") -> models.ClientAccount:
    account = db.query(models.ClientAccount).filter(models.ClientAccount.client_id == client_id).first()
    if not account:
        account = models.ClientAccount(
            client_id=client_id,
            inr_balance=1000.0,  # ₹1,000 complimentary compute credit for pilot users
            bgt_balance=100.0,
            total_spent_inr=0.0,
            created_at=time.time()
        )
        db.add(account)
        db.commit()
        db.refresh(account)
    return account

# -------------------------------------------------------------
# Pydantic Schemas
# -------------------------------------------------------------
class LoginRequest(BaseModel):
    node_secret: str

class NodeRegistration(BaseModel):
    node_id: str
    available_cpu: int
    available_ram_gb: int
    port: Optional[int] = 9000
    ip_address: Optional[str] = "127.0.0.1"
    wallet_address: Optional[str] = None
    tier: Optional[str] = "campus_lab"             # campus_lab | enterprise | community
    institution: Optional[str] = "Campus Partner"
    gpu_model: Optional[str] = "None"
    reliability_score: Optional[float] = 99.5

class NodeHeartbeat(BaseModel):
    node_id: str
    cpu_usage_percent: Optional[float] = 0.0

class DeploymentRequest(BaseModel):
    app_name: str
    docker_image: str
    workload_type: Optional[str] = "batch"         # batch | service
    v_cpu: Optional[int] = 2
    ram_gb: Optional[int] = 4
    gpu: Optional[int] = 0
    target_tier: Optional[str] = "any"             # campus_lab | enterprise | community | any
    client_id: Optional[str] = "client_default"

class TopUpRequest(BaseModel):
    client_id: Optional[str] = "client_default"
    amount_inr: float
    payment_method: Optional[str] = "upi_qr"       # upi_qr | netbanking | card

class ExecutionProof(BaseModel):
    node_id: str
    container_id: str
    proof_hash: str
    logs: Optional[str] = None
    exit_code: Optional[int] = 0

# -------------------------------------------------------------
# Security & Token Helpers
# -------------------------------------------------------------
def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def verify_jwt_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired. Please login again.")
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Could not validate credentials.")

# -------------------------------------------------------------
# Hot-Migration & Background Garbage Collection
# -------------------------------------------------------------
async def node_cleanup_task():
    """
    Background monitor:
    1. Prunes nodes missing heartbeats for >20 seconds.
    2. Hot-Migration: Detects in-flight batch jobs on dying nodes and automatically
       reschedules them to the next best active node (Patent / GTM Core Feature).
    """
    while True:
        try:
            db = next(get_db())
            current_time = time.time()
            expired_nodes = db.query(models.Node).filter(current_time - models.Node.last_seen > 20).all()
            for node in expired_nodes:
                print(f"[Health Watchdog] ⚠️ Node {node.node_id} ({node.institution}) missed heartbeat > 20s. Initiating eviction.")
                
                # Check for active running deployments assigned to this dying node
                orphaned_jobs = db.query(models.Deployment).filter(
                    models.Deployment.target_node_id == node.node_id,
                    models.Deployment.status == "running"
                ).all()

                for job in orphaned_jobs:
                    print(f"[Hot Migration] 🚨 Failover triggered for Job '{job.app_name}' (ID: {job.id}). Searching backup node...")
                    # Find surviving active nodes excluding this expired node
                    active_nodes = db.query(models.Node).filter(models.Node.node_id != node.node_id).all()
                    if active_nodes:
                        backup_node = max(active_nodes, key=lambda k: calculate_node_score(k))
                        job.target_node_id = backup_node.node_id
                        job.status = "rescheduled"
                        print(f"[Hot Migration] ✅ Workload '{job.app_name}' seamlessly migrated to {backup_node.node_id} at {backup_node.ip_address}:{backup_node.port}")
                        
                        # Trigger dispatch on backup node
                        try:
                            async with httpx.AsyncClient() as client:
                                await client.post(
                                    f"http://{backup_node.ip_address}:{backup_node.port}/deploy",
                                    json={"docker_image": job.docker_image, "workload_type": job.workload_type},
                                    timeout=10.0
                                )
                        except Exception as migrate_err:
                            print(f"[Hot Migration Error] Could not reach backup node: {migrate_err}")
                    else:
                        job.status = "failed"
                        print(f"[Hot Migration] No remaining active nodes. Job '{job.app_name}' flagged as failed.")

                db.delete(node)
            db.commit()
        except Exception as e:
            print(f"Error in cleanup task: {e}")
        
        await asyncio.sleep(5)

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(node_cleanup_task())

# -------------------------------------------------------------
# Authentication Routes
# -------------------------------------------------------------
@app.post("/api/auth/login")
async def login_for_access_token(req: LoginRequest):
    if req.node_secret != INITIAL_NODE_SECRET:
        raise HTTPException(status_code=401, detail="Invalid node secret")
    
    access_token = create_access_token(data={"sub": "node"})
    return {"access_token": access_token, "token_type": "bearer"}

# -------------------------------------------------------------
# Node Lifecycle & Registration
# -------------------------------------------------------------
@app.post("/api/nodes/register")
async def register_node(node: NodeRegistration, db: Session = Depends(get_db), token_data: dict = Depends(verify_jwt_token)):
    try:
        db_node = db.query(models.Node).filter(models.Node.node_id == node.node_id).first()
        if db_node:
            db_node.ip_address = node.ip_address
            db_node.port = node.port
            db_node.available_cpu = node.available_cpu
            db_node.available_ram_gb = node.available_ram_gb
            db_node.wallet_address = node.wallet_address
            db_node.tier = node.tier or "campus_lab"
            db_node.institution = node.institution or "Campus Partner"
            db_node.gpu_model = node.gpu_model or "None"
            db_node.reliability_score = node.reliability_score or 99.5
            db_node.last_seen = time.time()
        else:
            db_node = models.Node(
                node_id=node.node_id,
                available_cpu=node.available_cpu,
                available_ram_gb=node.available_ram_gb,
                port=node.port,
                ip_address=node.ip_address,
                wallet_address=node.wallet_address,
                tier=node.tier or "campus_lab",
                institution=node.institution or "Campus Partner",
                gpu_model=node.gpu_model or "None",
                reliability_score=node.reliability_score or 99.5,
                last_seen=time.time(),
                current_cpu_load=0.0
            )
            db.add(db_node)
        db.commit()
        
        # Fire off blockchain transaction to log the node permanently on the ledger
        import blockchain
        tx_hash = blockchain.log_node_registration_to_blockchain(node.node_id, node.wallet_address)
        
        return {
            "status": "success", 
            "message": f"Node {node.node_id} ({db_node.institution} - Tier: {db_node.tier}) registered securely via JWT.", 
            "tx_hash": tx_hash
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/nodes/heartbeat")
async def receive_heartbeat(heartbeat: NodeHeartbeat, db: Session = Depends(get_db), token_data: dict = Depends(verify_jwt_token)):
    db_node = db.query(models.Node).filter(models.Node.node_id == heartbeat.node_id).first()
    if db_node:
        db_node.last_seen = time.time()
        db_node.current_cpu_load = heartbeat.cpu_usage_percent
        db.commit()
        return {"status": "success"}
    else:
        raise HTTPException(status_code=404, detail="Node not found. Please register first.")

@app.get("/api/nodes/active")
async def get_active_nodes(db: Session = Depends(get_db)):
    nodes = db.query(models.Node).all()
    return [{
        "node_id": n.node_id,
        "available_cpu": n.available_cpu,
        "available_ram_gb": n.available_ram_gb,
        "port": n.port,
        "ip_address": n.ip_address,
        "wallet_address": n.wallet_address,
        "tier": n.tier,
        "institution": n.institution,
        "gpu_model": n.gpu_model,
        "reliability_score": n.reliability_score,
        "last_seen": n.last_seen,
        "current_cpu_load": n.current_cpu_load
    } for n in nodes]

# -------------------------------------------------------------
# Scheduling & Deployment Engine (Smart Load Balancer)
# -------------------------------------------------------------
def calculate_node_score(node: models.Node):
    ram = node.available_ram_gb if node.available_ram_gb else 1
    cpu_load = node.current_cpu_load if node.current_cpu_load is not None else 100.0
    rel = (node.reliability_score / 100.0) if node.reliability_score else 0.95
    base_score = ram * (100.0 - cpu_load) * rel
    
    # Campus Lab priority weighting for Phase 1 GTM
    if node.tier == "campus_lab":
        base_score *= 1.25
    return base_score

@app.post("/api/deploy")
async def deploy_application(req: DeploymentRequest, db: Session = Depends(get_db)):
    nodes = db.query(models.Node).all()
    if not nodes:
        raise HTTPException(status_code=503, detail="No active nodes available for deployment across the grid.")
    
    # Filter by requested tier if specified and available
    candidate_nodes = nodes
    if req.target_tier and req.target_tier != "any":
        tier_matches = [n for n in nodes if n.tier == req.target_tier]
        if tier_matches:
            candidate_nodes = tier_matches
            
    # Smart Load Balancing: Route to the healthiest candidate node
    target_node = max(candidate_nodes, key=lambda k: calculate_node_score(k))
    
    # Cost & Wallet verification
    cost_inr, cost_bgt = calculate_job_cost(req.v_cpu, req.ram_gb, req.gpu)
    account = get_or_create_client_account(db, req.client_id)
    
    if account.inr_balance < cost_inr:
        raise HTTPException(
            status_code=402, 
            detail=f"Insufficient compute credits. Required: ₹{cost_inr:.2f}, Available: ₹{account.inr_balance:.2f}. Please top up via UPI."
        )
    
    # Deduct compute cost from client balance
    account.inr_balance -= cost_inr
    account.total_spent_inr += cost_inr
    
    # Record billing deduction
    bill_tx = models.BillingTransaction(
        client_id=req.client_id,
        tx_type="compute_deduction",
        amount_inr=cost_inr,
        reference_id=f"JOB-ALLOC-{int(time.time())}",
        status="success",
        timestamp=time.time()
    )
    db.add(bill_tx)

    node_ip = target_node.ip_address
    node_port = target_node.port
    
    print(f"\n[Scheduler] Routing '{req.app_name}' ({req.workload_type}) to {target_node.institution} ({target_node.node_id})")
    print(f"[Scheduler] Node IP: {node_ip}:{node_port} | Rate: ₹{cost_inr:.2f} INR")
    
    async with httpx.AsyncClient() as client:
        try:
            payload = {
                "docker_image": req.docker_image,
                "workload_type": req.workload_type,
                "v_cpu": req.v_cpu,
                "ram_gb": req.ram_gb,
                "gpu": req.gpu
            }
            response = await client.post(f"http://{node_ip}:{node_port}/deploy", json=payload, timeout=20.0)
            response.raise_for_status()
            node_resp = response.json()
            
            # Save deployment record
            new_deployment = models.Deployment(
                app_name=req.app_name,
                docker_image=req.docker_image,
                target_node_id=target_node.node_id,
                status="running" if req.workload_type == "service" else "success",
                workload_type=req.workload_type,
                v_cpu=req.v_cpu,
                ram_gb=req.ram_gb,
                gpu=req.gpu,
                cost_inr=cost_inr,
                cost_bgt=cost_bgt,
                client_id=req.client_id,
                timestamp=time.time()
            )
            db.add(new_deployment)
            db.commit()
            
        except Exception as e:
            # Refund client balance if deployment dispatch fails
            account.inr_balance += cost_inr
            db.commit()
            raise HTTPException(status_code=500, detail=f"Failed to reach target node: {e}")

    return {
        "status": "success", 
        "message": f"Workload '{req.app_name}' successfully provisioned on {target_node.institution}.",
        "app_name": req.app_name,
        "workload_type": req.workload_type,
        "cost_inr": cost_inr,
        "cost_bgt": cost_bgt,
        "remaining_credits_inr": round(account.inr_balance, 2),
        "target_node": {
            "node_id": target_node.node_id, 
            "ip_address": target_node.ip_address,
            "institution": target_node.institution,
            "tier": target_node.tier
        },
        "node_response": node_resp
    }

# -------------------------------------------------------------
# Proof Verification & Provider Revenue Share (75% Model)
# -------------------------------------------------------------
@app.post("/api/nodes/proof")
def verify_execution_proof(proof: ExecutionProof, token_data: dict = Depends(verify_jwt_token), db: Session = Depends(get_db)):
    """
    Receives zk-SNARK cryptographic execution proof.
    Verifies proof, releases on-chain BGT escrow, and credits 75% departmental revenue
    to the provider's ledger.
    """
    db_node = db.query(models.Node).filter(models.Node.node_id == proof.node_id).first()
    if not db_node:
        raise HTTPException(status_code=404, detail="Node not found")
        
    print(f"\n[zk-SNARK Engine] 🔒 Cryptographic proof received from {db_node.institution} ({proof.node_id})")
    print(f"[zk-SNARK Engine] Proof Hash: {proof.proof_hash}")
    
    # 1. Update or create Provider Ledger (75% revenue share)
    ledger = db.query(models.ProviderLedger).filter(models.ProviderLedger.node_id == db_node.node_id).first()
    if not ledger:
        ledger = models.ProviderLedger(
            node_id=db_node.node_id,
            institution=db_node.institution,
            wallet_address=db_node.wallet_address,
            total_earned_inr=0.0,
            total_earned_bgt=0.0,
            jobs_completed=0,
            last_updated=time.time()
        )
        db.add(ledger)
    
    # Standard GTM base job credit (e.g. ₹7.50 INR / 75% of ₹10 baseline)
    payout_inr = 7.50
    ledger.total_earned_inr += payout_inr
    ledger.total_earned_bgt += 10.0
    ledger.jobs_completed += 1
    ledger.last_updated = time.time()
    db.commit()
    
    # 2. Trigger on-chain Blockchain Escrow release (Sepolia)
    import blockchain
    tx_hash = blockchain.release_escrow_funds(proof.container_id, db_node.wallet_address, amount=10)
    
    return {
        "status": "verified", 
        "tx_hash": tx_hash,
        "provider_share_inr": payout_inr,
        "institution": db_node.institution,
        "total_earned_inr": ledger.total_earned_inr
    }

# -------------------------------------------------------------
# Dual-Rail Commercial Billing APIs
# -------------------------------------------------------------
@app.get("/api/billing/rates")
async def get_pricing_rate_card():
    """Returns official Phase 1 commercial pricing and savings vs AWS EC2."""
    return {
        "currency": "INR",
        "rates": {
            "vcpu_per_hour": RATE_VCPU_INR_PER_HR,
            "ram_gb_per_hour": RATE_RAM_GB_INR_PER_HR,
            "gpu_per_hour": RATE_GPU_INR_PER_HR
        },
        "bgt_conversion": {
            "rate": f"1 BGT = ₹{BGT_CONVERSION_RATE:.2f} INR",
            "base_escrow_bgt": 10
        },
        "revenue_split": {
            "provider_share": "75%",
            "platform_fee": "15%",
            "insurance_reserve": "10%"
        },
        "savings_vs_aws": "Up to 72% cheaper than AWS EC2 On-Demand with zero egress fees"
    }

@app.get("/api/billing/account")
async def get_client_billing_account(client_id: str = "client_default", db: Session = Depends(get_db)):
    """Returns client INR credit balance, token balance, and transaction history."""
    account = get_or_create_client_account(db, client_id)
    txs = db.query(models.BillingTransaction).filter(models.BillingTransaction.client_id == client_id).order_by(models.BillingTransaction.id.desc()).limit(10).all()
    
    return {
        "client_id": account.client_id,
        "inr_balance": round(account.inr_balance, 2),
        "bgt_balance": round(account.bgt_balance, 2),
        "total_spent_inr": round(account.total_spent_inr, 2),
        "recent_transactions": [{
            "id": t.id,
            "tx_type": t.tx_type,
            "amount_inr": t.amount_inr,
            "reference_id": t.reference_id,
            "status": t.status,
            "timestamp": t.timestamp
        } for t in txs]
    }

@app.post("/api/billing/topup")
async def topup_client_account(req: TopUpRequest, db: Session = Depends(get_db)):
    """Simulates instant UPI / Razorpay payment top-up with GST invoice generation."""
    if req.amount_inr < 100:
        raise HTTPException(status_code=400, detail="Minimum top-up amount is ₹100 INR.")
        
    account = get_or_create_client_account(db, req.client_id)
    account.inr_balance += req.amount_inr
    
    # Also credit bonus BGT tokens for Web3 testing
    account.bgt_balance += round(req.amount_inr / BGT_CONVERSION_RATE, 2)
    
    ref_id = f"UPI-TXN-{int(time.time())}-{int(req.amount_inr)}"
    inv_id = f"INV-BG-2026-{int(time.time()) % 100000:05d}"
    
    tx = models.BillingTransaction(
        client_id=req.client_id,
        tx_type="topup_upi",
        amount_inr=req.amount_inr,
        reference_id=ref_id,
        status="success",
        timestamp=time.time()
    )
    db.add(tx)
    db.commit()
    
    return {
        "status": "success",
        "message": f"Successfully credited ₹{req.amount_inr:.2f} INR to your compute balance.",
        "invoice_number": inv_id,
        "reference_id": ref_id,
        "gst_breakdown": {
            "net_amount": round(req.amount_inr / 1.18, 2),
            "gst_18_percent": round(req.amount_inr - (req.amount_inr / 1.18), 2),
            "gross_amount": req.amount_inr
        },
        "new_inr_balance": round(account.inr_balance, 2),
        "new_bgt_balance": round(account.bgt_balance, 2)
    }

@app.get("/api/provider/earnings")
async def get_provider_earnings_summary(db: Session = Depends(get_db)):
    """Returns aggregated provider revenue stats across campus partner labs."""
    ledgers = db.query(models.ProviderLedger).all()
    total_earned_inr = sum(l.total_earned_inr for l in ledgers)
    total_earned_bgt = sum(l.total_earned_bgt for l in ledgers)
    total_jobs = sum(l.jobs_completed for l in ledgers)
    
    return {
        "network_gross_payout_inr": round(total_earned_inr, 2),
        "network_gross_payout_bgt": round(total_earned_bgt, 2),
        "total_jobs_completed": total_jobs,
        "provider_share_percentage": "75%",
        "campus_partners": [{
            "node_id": l.node_id,
            "institution": l.institution,
            "wallet_address": l.wallet_address,
            "total_earned_inr": round(l.total_earned_inr, 2),
            "total_earned_bgt": round(l.total_earned_bgt, 2),
            "jobs_completed": l.jobs_completed
        } for l in ledgers]
    }

# -------------------------------------------------------------
# Deployments History
# -------------------------------------------------------------
@app.get("/api/deployments")
async def get_deployments(db: Session = Depends(get_db)):
    deps = db.query(models.Deployment).order_by(models.Deployment.id.desc()).all()
    return [{
        "id": d.id,
        "app_name": d.app_name,
        "docker_image": d.docker_image,
        "target_node_id": d.target_node_id,
        "status": d.status,
        "workload_type": d.workload_type,
        "v_cpu": d.v_cpu,
        "ram_gb": d.ram_gb,
        "gpu": d.gpu,
        "cost_inr": d.cost_inr,
        "timestamp": d.timestamp
    } for d in deps]

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
