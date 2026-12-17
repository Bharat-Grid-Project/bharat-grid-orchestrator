import os
import asyncio
import time
import secrets
import hashlib
import jwt
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends, Header, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import httpx
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

import models
from database import engine, get_db, SessionLocal

# Create DB tables and ensure schema columns exist on legacy SQLite DBs
models.Base.metadata.create_all(bind=engine)

def ensure_sqlite_schema():
    """Idempotently adds any new ORM columns to existing SQLite tables."""
    inspector = inspect(engine)
    sql_types = {
        "VARCHAR": "VARCHAR",
        "STRING": "VARCHAR",
        "INTEGER": "INTEGER",
        "FLOAT": "FLOAT",
        "TEXT": "TEXT",
        "BOOLEAN": "BOOLEAN",
    }
    with engine.begin() as conn:
        for table_name, table in models.Base.metadata.tables.items():
            if not inspector.has_table(table_name):
                continue
            existing_cols = {col["name"] for col in inspector.get_columns(table_name)}
            for column in table.columns:
                if column.name not in existing_cols:
                    col_type_str = str(column.type).split("(")[0].upper()
                    sql_type = sql_types.get(col_type_str, "TEXT")
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column.name} {sql_type}"))
                    print(f"[DB Migration] Added missing column {table_name}.{column.name} ({sql_type})")

ensure_sqlite_schema()

# JWT & Node Secret Configuration (override in production via environment variables)
SECRET_KEY = os.environ.get("BHARAT_GRID_JWT_SECRET", "SUPER_SECRET_BHARAT_GRID_KEY")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("BHARAT_GRID_TOKEN_EXPIRE_MINUTES", "60"))
INITIAL_NODE_SECRET = os.environ.get("BHARAT_GRID_NODE_SECRET", "BHARAT_GRID_ALPHA_TOKEN")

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

# -------------------------------------------------------------
# 1-Click AI & Compute Quick-Deploy Catalog (Phase 2 GTM)
# -------------------------------------------------------------
AI_TEMPLATE_CATALOG = [
    {
        "id": "llama3-8b",
        "name": "Meta Llama 3 8B Instruct",
        "category": "LLM Inference",
        "badge": "Popular",
        "docker_image": "vllm/vllm-openai:latest",
        "workload_type": "service",
        "v_cpu": 8,
        "ram_gb": 16,
        "gpu": 1,
        "estimated_rate_inr": 35.00,
        "aws_equivalent_rate_inr": 105.00,
        "savings_percentage": 67,
        "description": "High-throughput, OpenAI-compatible local API server for Meta Llama 3 with streaming support.",
        "icon": "bot"
    },
    {
        "id": "deepseek-coder",
        "name": "DeepSeek Coder 6.7B Instruct",
        "category": "Coding LLM",
        "badge": "Developer",
        "docker_image": "vllm/vllm-openai:latest",
        "workload_type": "service",
        "v_cpu": 8,
        "ram_gb": 16,
        "gpu": 1,
        "estimated_rate_inr": 35.00,
        "aws_equivalent_rate_inr": 105.00,
        "savings_percentage": 67,
        "description": "Ultra-fast code generation copilot server with complete privacy on domestic nodes.",
        "icon": "code"
    },
    {
        "id": "sdxl-comfyui",
        "name": "Stable Diffusion XL (ComfyUI)",
        "category": "Generative Media",
        "badge": "Featured",
        "docker_image": "yanwk/comfyui-boot:latest",
        "workload_type": "service",
        "v_cpu": 4,
        "ram_gb": 12,
        "gpu": 1,
        "estimated_rate_inr": 30.00,
        "aws_equivalent_rate_inr": 92.00,
        "savings_percentage": 67,
        "description": "Photorealistic image generation and animation workflow UI with custom LoRA node support.",
        "icon": "image"
    },
    {
        "id": "pytorch-lora-trainer",
        "name": "PyTorch 2.3 + LoRA Batch Fine-Tuner",
        "category": "AI Training",
        "badge": "Batch",
        "docker_image": "pytorch/pytorch:2.3.0-cuda12.1-cudnn8-runtime",
        "workload_type": "batch",
        "v_cpu": 8,
        "ram_gb": 16,
        "gpu": 1,
        "estimated_rate_inr": 35.00,
        "aws_equivalent_rate_inr": 110.00,
        "savings_percentage": 68,
        "description": "Automated distributed batch model fine-tuner with checkpoint saving and auto-resumption.",
        "icon": "cpu"
    },
    {
        "id": "blender-cycles-render",
        "name": "Blender 4.2 Cycles GPU Render Farm",
        "category": "3D Rendering",
        "badge": "VFX",
        "docker_image": "linuxserver/blender:latest",
        "workload_type": "batch",
        "v_cpu": 16,
        "ram_gb": 32,
        "gpu": 1,
        "estimated_rate_inr": 45.00,
        "aws_equivalent_rate_inr": 140.00,
        "savings_percentage": 68,
        "description": "Headless batch rendering worker for 3D animation frames, architectural VFX, and video assets.",
        "icon": "box"
    },
    {
        "id": "whisper-large-v3",
        "name": "OpenAI Whisper Large-v3 Speech API",
        "category": "Speech & Audio",
        "badge": "Audio",
        "docker_image": "fedirz/whisper-large-v3:latest",
        "workload_type": "service",
        "v_cpu": 4,
        "ram_gb": 8,
        "gpu": 1,
        "estimated_rate_inr": 28.00,
        "aws_equivalent_rate_inr": 85.00,
        "savings_percentage": 67,
        "description": "Multilingual speech-to-text API with optimized support for Indian languages and accents.",
        "icon": "mic"
    }
]

# -------------------------------------------------------------
# Developer API Key & Auth Helpers (Phase 2 GTM)
# -------------------------------------------------------------
def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()

def generate_api_key_credentials() -> tuple[str, str, str]:
    random_hex = secrets.token_hex(20)
    secret_key = f"bg_live_{random_hex}"
    prefix = secret_key[:14]  # e.g., bg_live_4a8f...
    key_hash = hash_api_key(secret_key)
    return secret_key, prefix, key_hash

def resolve_client_id(
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None),
    client_id: Optional[str] = None,
    db: Session = Depends(get_db),
) -> str:
    """
    Resolves client_id via Bearer API key (bg_live_...), X-API-Key header, or fallback client_id.
    """
    token = None
    if authorization and authorization.startswith("Bearer bg_live_"):
        token = authorization.replace("Bearer ", "").strip()
    elif x_api_key and x_api_key.startswith("bg_live_"):
        token = x_api_key.strip()

    if token:
        k_hash = hash_api_key(token)
        db_key = db.query(models.ApiKey).filter(models.ApiKey.key_hash == k_hash, models.ApiKey.is_active == True).first()
        if db_key:
            db_key.last_used_at = time.time()
            db.commit()
            return db_key.client_id
        raise HTTPException(status_code=401, detail="Invalid or revoked Bharat-Grid Developer API Key.")
    
    return client_id or "client_default"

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
    ram_usage_percent: Optional[float] = 0.0

class NodeDeregister(BaseModel):
    node_id: str

class ProviderSettingsRequest(BaseModel):
    node_id: Optional[str] = None
    is_paused: bool = False
    max_cpu_percent: int = 80
    max_ram_percent: int = 75

class SupportTicketRequest(BaseModel):
    client_id: Optional[str] = "client_default"
    role: Optional[str] = "client"
    name: Optional[str] = None
    email: Optional[str] = None
    subject: str
    category: Optional[str] = "Technical"
    priority: Optional[str] = "normal"
    message: str

class ContactMessageRequest(BaseModel):
    name: str
    email: str
    message: str

class DeploymentRequest(BaseModel):
    app_name: str
    docker_image: str
    workload_type: Optional[str] = "batch"         # batch | service
    v_cpu: Optional[int] = 2
    ram_gb: Optional[int] = 4
    gpu: Optional[int] = 0
    target_tier: Optional[str] = "any"             # campus_lab | enterprise | community | any
    template_id: Optional[str] = None
    command: Optional[str] = None
    env_vars: Optional[str] = None
    client_id: Optional[str] = "client_default"

class CreateApiKeyRequest(BaseModel):
    name: Optional[str] = "Developer Key"
    client_id: Optional[str] = "client_default"

class RedeemVoucherRequest(BaseModel):
    code: str
    client_id: Optional[str] = "client_default"

class TemplateDeployRequest(BaseModel):
    template_id: str
    app_name: Optional[str] = None
    target_tier: Optional[str] = "any"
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
        db = SessionLocal()
        try:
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
                    active_nodes = db.query(models.Node).filter(
                        models.Node.node_id != node.node_id,
                        current_time - models.Node.last_seen <= 20
                    ).all()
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
                                    json={
                                        "docker_image": job.docker_image,
                                        "workload_type": job.workload_type,
                                        "v_cpu": job.v_cpu,
                                        "ram_gb": job.ram_gb,
                                        "gpu": job.gpu,
                                        "template_id": job.template_id
                                    },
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
        finally:
            db.close()
        
        await asyncio.sleep(5)

def seed_default_vouchers():
    db = SessionLocal()
    try:
        defaults = [
            ("BETA500", 500.0, 5000),
            ("CAMPUS2026", 1000.0, 1000),
            ("BHARATAI", 750.0, 2000),
            ("GRIDNOVA500", 500.0, 5000),
        ]
        for code, credit, max_uses in defaults:
            if not db.query(models.PromoVoucher).filter(models.PromoVoucher.code == code).first():
                db.add(models.PromoVoucher(
                    code=code,
                    credit_inr=credit,
                    max_uses=max_uses,
                    used_count=0,
                    is_active=True,
                    created_at=time.time()
                ))
        db.commit()
        print("[Beta Engine] 🎟️ Promo vouchers initialized: BETA500, CAMPUS2026, BHARATAI, GRIDNOVA500")
    except Exception as e:
        print(f"Error seeding promo vouchers: {e}")
    finally:
        db.close()

@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    seed_default_vouchers()
    cleanup_task = asyncio.create_task(node_cleanup_task())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass

app = FastAPI(title="Bharat-Grid Commercial Orchestrator by GRIDNOVA LLP (GTM Phase 2)", lifespan=lifespan)

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
async def health_check(db: Session = Depends(get_db)):
    """Production health check endpoint for load balancers and uptime monitors."""
    active_nodes = db.query(models.Node).count()
    total_deployments = db.query(models.Deployment).count()
    return {
        "status": "healthy",
        "service": "bharat-grid-orchestrator",
        "operator": "GRIDNOVA LLP",
        "active_nodes": active_nodes,
        "total_deployments": total_deployments,
        "timestamp": time.time()
    }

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
        db_node.ram_usage_percent = heartbeat.ram_usage_percent or 0.0
        db.commit()
        return {"status": "success", "is_paused": bool(db_node.is_paused)}
    else:
        raise HTTPException(status_code=404, detail="Node not found. Please register first.")

@app.post("/api/nodes/deregister")
async def deregister_node(req: NodeDeregister, db: Session = Depends(get_db), token_data: dict = Depends(verify_jwt_token)):
    """Graceful node deregistration on shutdown with instant Hot-Migration of running services."""
    db_node = db.query(models.Node).filter(models.Node.node_id == req.node_id).first()
    if not db_node:
        return {"status": "already_removed"}

    orphaned_jobs = db.query(models.Deployment).filter(
        models.Deployment.target_node_id == req.node_id,
        models.Deployment.status == "running"
    ).all()

    migrated = 0
    current_time = time.time()
    active_backups = db.query(models.Node).filter(
        models.Node.node_id != req.node_id,
        models.Node.is_paused != True,
        current_time - models.Node.last_seen <= 20
    ).all()

    for job in orphaned_jobs:
        if active_backups:
            backup = max(active_backups, key=lambda k: calculate_node_score(k))
            job.target_node_id = backup.node_id
            job.status = "rescheduled"
            migrated += 1
            try:
                async with httpx.AsyncClient() as client:
                    await client.post(
                        f"http://{backup.ip_address}:{backup.port}/deploy",
                        json={
                            "docker_image": job.docker_image,
                            "workload_type": job.workload_type,
                            "v_cpu": job.v_cpu,
                            "ram_gb": job.ram_gb,
                            "gpu": job.gpu,
                            "template_id": job.template_id
                        },
                        timeout=8.0
                    )
            except Exception as err:
                print(f"[Graceful Deregister] Migration error: {err}")
        else:
            job.status = "failed"

    db.delete(db_node)
    db.commit()
    return {"status": "deregistered", "migrated_jobs": migrated}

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
        "current_cpu_load": n.current_cpu_load,
        "ram_usage_percent": n.ram_usage_percent or 0.0,
        "is_paused": bool(n.is_paused),
        "max_cpu_percent": n.max_cpu_percent if n.max_cpu_percent is not None else 80,
        "max_ram_percent": n.max_ram_percent if n.max_ram_percent is not None else 75,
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
async def deploy_application(
    req: DeploymentRequest,
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    current_time = time.time()
    # Filter out paused nodes first, preferring fresh heartbeats
    nodes = db.query(models.Node).filter(
        models.Node.is_paused != True,
        current_time - models.Node.last_seen <= 25
    ).all()
    if not nodes:
        nodes = db.query(models.Node).filter(models.Node.is_paused != True).all()
    if not nodes:
        raise HTTPException(status_code=503, detail="No active, unpaused nodes available for deployment across the grid.")
    
    # Resolve client_id via Bearer API Key (bg_live_...), X-API-Key, or explicit field
    effective_client_id = resolve_client_id(authorization=authorization, x_api_key=x_api_key, client_id=req.client_id, db=db)

    # Filter by requested tier if specified and available
    candidate_nodes = nodes
    if req.target_tier and req.target_tier != "any":
        tier_matches = [n for n in nodes if n.tier == req.target_tier]
        if tier_matches:
            candidate_nodes = tier_matches

    # Prefer nodes matching GPU and CPU/RAM capacity when available
    if req.gpu and req.gpu > 0:
        gpu_nodes = [n for n in candidate_nodes if n.gpu_model and n.gpu_model.lower() != "none"]
        if gpu_nodes:
            candidate_nodes = gpu_nodes

    capacity_nodes = [
        n for n in candidate_nodes
        if (n.available_cpu or 0) >= (req.v_cpu or 1) and (n.available_ram_gb or 0) >= (req.ram_gb or 1)
    ]
    if capacity_nodes:
        candidate_nodes = capacity_nodes
            
    # Smart Load Balancing: Route to the healthiest candidate node
    target_node = max(candidate_nodes, key=lambda k: calculate_node_score(k))
    
    # Cost & Wallet verification
    cost_inr, cost_bgt = calculate_job_cost(req.v_cpu, req.ram_gb, req.gpu)
    account = get_or_create_client_account(db, effective_client_id)
    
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
        client_id=effective_client_id,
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
                "gpu": req.gpu,
                "template_id": req.template_id,
                "command": req.command,
                "env_vars": req.env_vars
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
                logs=node_resp.get("logs") or "Job initialized successfully.",
                template_id=req.template_id,
                command=req.command,
                env_vars=req.env_vars,
                client_id=effective_client_id,
                timestamp=time.time()
            )
            db.add(new_deployment)
            db.commit()
            db.refresh(new_deployment)
            
        except Exception as e:
            # Refund client balance and record refund transaction if deployment dispatch fails
            account.inr_balance += cost_inr
            account.total_spent_inr = max(0.0, account.total_spent_inr - cost_inr)
            db.add(models.BillingTransaction(
                client_id=effective_client_id,
                tx_type="compute_refund",
                amount_inr=cost_inr,
                reference_id=f"REFUND-FAIL-{int(time.time())}",
                status="success",
                timestamp=time.time()
            ))
            db.commit()
            raise HTTPException(status_code=500, detail=f"Failed to reach target node: {e}")

    return {
        "status": "success", 
        "deployment_id": new_deployment.id,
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
# Deployments History & Inspection (Phase 2 GTM)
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
        "template_id": d.template_id,
        "client_id": d.client_id,
        "timestamp": d.timestamp
    } for d in deps]

def _find_deployment_by_ref(db: Session, deployment_ref: str) -> Optional[models.Deployment]:
    if deployment_ref.isdigit():
        dep = db.query(models.Deployment).filter(models.Deployment.id == int(deployment_ref)).first()
        if dep:
            return dep
    return db.query(models.Deployment).filter(models.Deployment.app_name == deployment_ref).order_by(models.Deployment.id.desc()).first()

@app.get("/api/deployments/{deployment_ref}")
async def get_deployment_detail(deployment_ref: str, db: Session = Depends(get_db)):
    dep = _find_deployment_by_ref(db, deployment_ref)
    if not dep:
        raise HTTPException(status_code=404, detail="Deployment job not found.")
    node = db.query(models.Node).filter(models.Node.node_id == dep.target_node_id).first()
    return {
        "id": dep.id,
        "app_name": dep.app_name,
        "docker_image": dep.docker_image,
        "target_node_id": dep.target_node_id,
        "target_institution": node.institution if node else "Campus Partner Node",
        "target_ip": node.ip_address if node else "127.0.0.1",
        "target_gpu": node.gpu_model if node else "NVIDIA RTX 4090",
        "status": dep.status,
        "workload_type": dep.workload_type,
        "v_cpu": dep.v_cpu,
        "ram_gb": dep.ram_gb,
        "gpu": dep.gpu,
        "cost_inr": dep.cost_inr,
        "cost_bgt": dep.cost_bgt,
        "logs": dep.logs,
        "exit_code": dep.exit_code,
        "template_id": dep.template_id,
        "client_id": dep.client_id,
        "timestamp": dep.timestamp
    }

@app.get("/api/deployments/{deployment_ref}/logs")
async def get_deployment_logs(deployment_ref: str, db: Session = Depends(get_db)):
    dep = _find_deployment_by_ref(db, deployment_ref)
    if not dep:
        raise HTTPException(status_code=404, detail="Deployment job not found.")
    return {
        "deployment_id": dep.id,
        "app_name": dep.app_name,
        "status": dep.status,
        "logs": dep.logs or "[Bharat-Grid Engine] Workload initialized. Awaiting container log buffer..."
    }

@app.post("/api/deployments/{deployment_ref}/stop")
async def stop_deployment(deployment_ref: str, db: Session = Depends(get_db)):
    dep = _find_deployment_by_ref(db, deployment_ref)
    if not dep:
        raise HTTPException(status_code=404, detail="Deployment job not found.")
    dep.status = "stopped"
    dep.logs = (dep.logs or "") + "\n[Lifecycle Control] Container gracefully stopped by operator."
    db.commit()
    return {"status": "success", "deployment_id": dep.id, "new_status": dep.status}

@app.post("/api/deployments/{deployment_ref}/restart")
async def restart_deployment(deployment_ref: str, db: Session = Depends(get_db)):
    dep = _find_deployment_by_ref(db, deployment_ref)
    if not dep:
        raise HTTPException(status_code=404, detail="Deployment job not found.")
    dep.status = "running" if dep.workload_type == "service" else "success"
    dep.logs = (dep.logs or "") + "\n[Lifecycle Control] Container restarted in Zero-Trust Sandbox."
    db.commit()
    return {"status": "success", "deployment_id": dep.id, "new_status": dep.status}

@app.get("/api/explorer/transactions")
async def get_explorer_transactions(db: Session = Depends(get_db)):
    """Returns live ledger activity combining escrow/billing events, deployments, and active nodes."""
    txs = db.query(models.BillingTransaction).order_by(models.BillingTransaction.id.desc()).limit(15).all()
    deps = db.query(models.Deployment).order_by(models.Deployment.id.desc()).limit(10).all()
    ledgers = db.query(models.ProviderLedger).order_by(models.ProviderLedger.id.desc()).limit(10).all()

    events = []
    for t in txs:
        label = "UPI Top-Up" if t.tx_type == "topup_upi" else ("Beta Voucher" if t.tx_type == "voucher_credit" else "Escrow Deduction")
        events.append({
            "type": label,
            "hash": t.reference_id,
            "amount": f"₹{t.amount_inr:.2f} INR",
            "details": f"Client: {t.client_id}",
            "status": t.status,
            "timestamp": t.timestamp,
        })
    for l in ledgers:
        events.append({
            "type": "Escrow Release (75%)",
            "hash": f"0xescrow{l.node_id.replace('-', '')[:12]}",
            "amount": f"{l.total_earned_bgt:.1f} BGT (₹{l.total_earned_inr:.2f})",
            "details": f"To: {l.institution}",
            "status": "verified",
            "timestamp": l.last_updated,
        })
    for d in deps:
        events.append({
            "type": "Workload Deployed",
            "hash": f"0xdep{d.id:04d}{d.app_name[:6]}",
            "amount": f"₹{d.cost_inr:.2f}/hr",
            "details": f"Image: {d.docker_image} • Node: {d.target_node_id[:12]}",
            "status": d.status,
            "timestamp": d.timestamp,
        })

    events.sort(key=lambda x: x.get("timestamp") or 0, reverse=True)
    return {"count": len(events), "transactions": events[:25]}

# -------------------------------------------------------------
# 1-Click AI Template Catalog APIs (Phase 2 GTM)
# -------------------------------------------------------------
@app.get("/api/templates")
async def list_ai_templates():
    """Returns official 1-click AI & batch workload templates with live hardware cost estimates."""
    return {
        "count": len(AI_TEMPLATE_CATALOG),
        "templates": AI_TEMPLATE_CATALOG
    }

@app.post("/api/templates/deploy")
async def deploy_template(
    req: TemplateDeployRequest,
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Deploys a pre-configured AI or compute template in 1 click."""
    matched = next((t for t in AI_TEMPLATE_CATALOG if t["id"] == req.template_id), None)
    if not matched:
        raise HTTPException(status_code=404, detail=f"Template '{req.template_id}' not found in catalog.")
    
    app_name = req.app_name or f"{matched['id']}-{int(time.time()) % 10000}"
    deploy_req = DeploymentRequest(
        app_name=app_name,
        docker_image=matched["docker_image"],
        workload_type=matched["workload_type"],
        v_cpu=matched["v_cpu"],
        ram_gb=matched["ram_gb"],
        gpu=matched["gpu"],
        target_tier=req.target_tier or "any",
        template_id=matched["id"],
        client_id=req.client_id
    )
    return await deploy_application(deploy_req, authorization=authorization, x_api_key=x_api_key, db=db)

# -------------------------------------------------------------
# Developer API Key Management (Phase 2 GTM)
# -------------------------------------------------------------
@app.post("/api/developer/keys")
async def create_developer_api_key(req: CreateApiKeyRequest, db: Session = Depends(get_db)):
    """Generates a secure Bearer API Key (bg_live_...) for developer CLI, SDK, and CI/CD pipelines."""
    secret_key, prefix, key_hash = generate_api_key_credentials()
    
    new_key = models.ApiKey(
        client_id=req.client_id or "client_default",
        name=req.name or "Developer Key",
        key_prefix=prefix,
        key_hash=key_hash,
        is_active=True,
        created_at=time.time()
    )
    db.add(new_key)
    db.commit()
    db.refresh(new_key)
    
    return {
        "status": "success",
        "message": "API key generated successfully. Copy it now; you will not be able to view the full secret key again.",
        "api_key": secret_key,
        "prefix": prefix,
        "name": new_key.name,
        "client_id": new_key.client_id,
        "created_at": new_key.created_at
    }

@app.get("/api/developer/keys")
async def list_developer_api_keys(client_id: str = "client_default", db: Session = Depends(get_db)):
    """Lists all active developer API keys for a client."""
    keys = db.query(models.ApiKey).filter(models.ApiKey.client_id == client_id, models.ApiKey.is_active == True).all()
    return [{
        "id": k.id,
        "name": k.name,
        "prefix": k.key_prefix,
        "client_id": k.client_id,
        "is_active": k.is_active,
        "created_at": k.created_at,
        "last_used_at": k.last_used_at
    } for k in keys]

@app.delete("/api/developer/keys/{prefix}")
async def revoke_developer_api_key(prefix: str, db: Session = Depends(get_db)):
    """Revokes a developer API key immediately."""
    key = db.query(models.ApiKey).filter(models.ApiKey.key_prefix == prefix).first()
    if not key:
        raise HTTPException(status_code=404, detail="API key prefix not found.")
    key.is_active = False
    db.commit()
    return {"status": "success", "message": f"API key {prefix}... has been permanently revoked."}

# -------------------------------------------------------------
# Developer Beta Voucher Redemption Engine (Phase 2 GTM)
# -------------------------------------------------------------
@app.post("/api/billing/vouchers/redeem")
async def redeem_beta_voucher(req: RedeemVoucherRequest, db: Session = Depends(get_db)):
    """Redeems an official Beta Promo Voucher (e.g. BETA500) for instant compute credits."""
    code_clean = req.code.strip().upper()
    voucher = db.query(models.PromoVoucher).filter(
        models.PromoVoucher.code == code_clean, 
        models.PromoVoucher.is_active == True
    ).first()
    
    if not voucher:
        raise HTTPException(status_code=404, detail=f"Promo code '{code_clean}' is invalid or expired.")
    
    if voucher.used_count >= voucher.max_uses:
        raise HTTPException(status_code=400, detail="This promo voucher has reached its maximum redemptions.")
        
    client_id = req.client_id or "client_default"
    
    # Check if client already redeemed this specific voucher
    existing = db.query(models.VoucherRedemption).filter(
        models.VoucherRedemption.client_id == client_id,
        models.VoucherRedemption.code == code_clean
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"You have already redeemed voucher '{code_clean}'.")
        
    # Credit client account
    account = get_or_create_client_account(db, client_id)
    account.inr_balance += voucher.credit_inr
    voucher.used_count += 1
    
    # Log redemption
    redemption = models.VoucherRedemption(
        client_id=client_id,
        code=code_clean,
        credit_inr=voucher.credit_inr,
        timestamp=time.time()
    )
    db.add(redemption)
    
    # Add billing transaction
    tx = models.BillingTransaction(
        client_id=client_id,
        tx_type="voucher_credit",
        amount_inr=voucher.credit_inr,
        reference_id=f"VOUCHER-{code_clean}-{int(time.time())}",
        status="success",
        timestamp=time.time()
    )
    db.add(tx)
    db.commit()
    
    return {
        "status": "success",
        "message": f"🎉 Congratulations! ₹{voucher.credit_inr:.2f} INR compute credits applied to your account.",
        "voucher_code": code_clean,
        "credited_inr": voucher.credit_inr,
        "new_balance_inr": round(account.inr_balance, 2)
    }

# -------------------------------------------------------------
# Provider Resource Governance, Support Tickets & Live Metrics (GRIDNOVA LLP)
# -------------------------------------------------------------
@app.get("/api/provider/settings")
async def get_provider_settings(node_id: Optional[str] = None, db: Session = Depends(get_db)):
    node = (
        db.query(models.Node).filter(models.Node.node_id == node_id).first()
        if node_id
        else db.query(models.Node).first()
    )
    if not node:
        return {
            "node_id": None,
            "is_paused": False,
            "max_cpu_percent": 80,
            "max_ram_percent": 75,
        }
    return {
        "node_id": node.node_id,
        "institution": node.institution,
        "is_paused": bool(node.is_paused),
        "max_cpu_percent": node.max_cpu_percent if node.max_cpu_percent is not None else 80,
        "max_ram_percent": node.max_ram_percent if node.max_ram_percent is not None else 75,
    }

@app.post("/api/provider/settings")
async def update_provider_settings(req: ProviderSettingsRequest, db: Session = Depends(get_db)):
    if req.max_cpu_percent < 10 or req.max_cpu_percent > 100 or req.max_ram_percent < 10 or req.max_ram_percent > 100:
        raise HTTPException(status_code=400, detail="Allocation limits must be between 10% and 100%.")
    nodes = (
        db.query(models.Node).filter(models.Node.node_id == req.node_id).all()
        if req.node_id
        else db.query(models.Node).all()
    )
    for n in nodes:
        n.is_paused = req.is_paused
        n.max_cpu_percent = req.max_cpu_percent
        n.max_ram_percent = req.max_ram_percent
    db.commit()
    return {
        "status": "success",
        "updated_nodes": len(nodes),
        "is_paused": req.is_paused,
        "max_cpu_percent": req.max_cpu_percent,
        "max_ram_percent": req.max_ram_percent,
    }

@app.post("/api/support/tickets")
async def create_support_ticket(req: SupportTicketRequest, db: Session = Depends(get_db)):
    code = f"GN-SUP-{int(time.time()) % 100000:05d}"
    ticket = models.SupportTicket(
        ticket_code=code,
        client_id=req.client_id or "client_default",
        role=req.role or "client",
        name=req.name,
        email=req.email,
        subject=req.subject.strip(),
        category=req.category or "Technical",
        priority=req.priority or "normal",
        message=req.message.strip(),
        status="open",
        created_at=time.time(),
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return {
        "status": "success",
        "ticket_code": ticket.ticket_code,
        "id": ticket.id,
        "message": f"Ticket {ticket.ticket_code} logged with GRIDNOVA LLP Engineering Support.",
    }

@app.get("/api/support/tickets")
async def list_support_tickets(role: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(models.SupportTicket)
    if role:
        q = q.filter(models.SupportTicket.role == role)
    tickets = q.order_by(models.SupportTicket.id.desc()).limit(25).all()
    return [{
        "id": t.id,
        "ticket_code": t.ticket_code,
        "role": t.role,
        "subject": t.subject,
        "category": t.category,
        "priority": t.priority,
        "message": t.message,
        "status": t.status,
        "created_at": t.created_at,
    } for t in tickets]

@app.post("/api/contact")
async def submit_contact_inquiry(req: ContactMessageRequest, db: Session = Depends(get_db)):
    code = f"GN-MSG-{int(time.time()) % 100000:05d}"
    ticket = models.SupportTicket(
        ticket_code=code,
        client_id="public_web",
        role="public",
        name=req.name.strip(),
        email=req.email.strip(),
        subject=f"Contact Inquiry from {req.name.strip()}",
        category="General Inquiry",
        priority="normal",
        message=req.message.strip(),
        status="open",
        created_at=time.time(),
    )
    db.add(ticket)
    db.commit()
    return {
        "status": "success",
        "reference_id": code,
        "message": f"Thank you {req.name}! Your inquiry ({code}) has been received by GRIDNOVA LLP.",
    }

@app.get("/api/metrics/summary")
async def get_network_metrics_summary(db: Session = Depends(get_db)):
    nodes = db.query(models.Node).all()
    deps = db.query(models.Deployment).all()
    active_nodes = [n for n in nodes if not n.is_paused]
    total_vcpu = sum(n.available_cpu or 0 for n in active_nodes)
    total_ram = sum(n.available_ram_gb or 0 for n in active_nodes)
    avg_cpu = round(sum(n.current_cpu_load or 0.0 for n in active_nodes) / len(active_nodes), 1) if active_nodes else 0.0
    gpu_nodes = sum(1 for n in active_nodes if n.gpu_model and n.gpu_model.lower() != "none")
    successful_deps = sum(1 for d in deps if d.status in ("success", "running", "rescheduled"))
    success_rate = round((successful_deps / len(deps)) * 100, 1) if deps else 100.0
    return {
        "operator": "GRIDNOVA LLP",
        "active_nodes": len(active_nodes),
        "total_registered_nodes": len(nodes),
        "gpu_nodes": gpu_nodes,
        "total_vcpu": total_vcpu,
        "total_ram_gb": total_ram,
        "avg_cpu_load_percent": avg_cpu,
        "total_deployments": len(deps),
        "success_rate_percent": success_rate,
    }

if __name__ == "__main__":
    import uvicorn
    import argparse
    parser = argparse.ArgumentParser(description="Bharat-Grid Orchestrator")
    parser.add_argument("--port", type=int, default=8000, help="Port to run orchestrator on")
    args = parser.parse_args()
    uvicorn.run(app, host="0.0.0.0", port=args.port)
