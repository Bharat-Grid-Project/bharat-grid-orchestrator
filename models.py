from sqlalchemy import Column, Integer, String, Float, Text
from database import Base

class Node(Base):
    __tablename__ = "nodes"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(String, unique=True, index=True)
    available_cpu = Column(Integer)
    available_ram_gb = Column(Integer)
    port = Column(Integer)
    ip_address = Column(String)
    wallet_address = Column(String, nullable=True)
    tier = Column(String, default="campus_lab")            # campus_lab | enterprise | community
    institution = Column(String, default="Campus Partner")  # e.g., IIT Delhi AI Lab
    gpu_model = Column(String, default="None")             # e.g., NVIDIA RTX 4090
    reliability_score = Column(Float, default=99.5)
    last_seen = Column(Float)
    current_cpu_load = Column(Float, default=0.0)

class Deployment(Base):
    __tablename__ = "deployments"

    id = Column(Integer, primary_key=True, index=True)
    app_name = Column(String, index=True)
    docker_image = Column(String)
    target_node_id = Column(String)
    status = Column(String)                                # pending | running | success | failed | rescheduled
    workload_type = Column(String, default="batch")        # batch | service
    v_cpu = Column(Integer, default=2)
    ram_gb = Column(Integer, default=4)
    gpu = Column(Integer, default=0)
    cost_inr = Column(Float, default=0.0)
    cost_bgt = Column(Float, default=0.0)
    logs = Column(Text, nullable=True)
    exit_code = Column(Integer, default=0)
    client_id = Column(String, default="client_default")
    timestamp = Column(Float)

class ClientAccount(Base):
    __tablename__ = "client_accounts"

    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(String, unique=True, index=True)
    inr_balance = Column(Float, default=1000.0)             # Pilot promotion: ₹1,000 complimentary compute credits
    bgt_balance = Column(Float, default=100.0)
    total_spent_inr = Column(Float, default=0.0)
    created_at = Column(Float)

class ProviderLedger(Base):
    __tablename__ = "provider_ledgers"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(String, index=True)
    institution = Column(String)
    wallet_address = Column(String, nullable=True)
    total_earned_inr = Column(Float, default=0.0)           # 75% provider departmental share
    total_earned_bgt = Column(Float, default=0.0)
    jobs_completed = Column(Integer, default=0)
    last_updated = Column(Float)

class BillingTransaction(Base):
    __tablename__ = "billing_transactions"

    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(String, index=True)
    tx_type = Column(String)                                # topup_upi | compute_deduction | provider_payout
    amount_inr = Column(Float)
    reference_id = Column(String)                           # e.g., UPI-REF-XXXX / INV-BG-2026-XXXX
    status = Column(String, default="success")
    timestamp = Column(Float)
