# 💊 Pharmaceutical Supply Chain Agentic AI

### An Intelligent, Secure & Reliable Pharmaceutical Supply Chain Management Platform

[![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688.svg)](https://fastapi.tiangolo.com/)
[![Streamlit](https://img.shields.io/badge/Frontend-Streamlit-FF4B4B.svg)](https://streamlit.io/)
[![AI](https://img.shields.io/badge/AI-Agentic%20AI-purple.svg)](https://github.com/)
[![EPCIS](https://img.shields.io/badge/Standard-GS1%20EPCIS-orange.svg)](https://www.gs1.org/standards/epcis)

## 📌 Project Overview

Pharmaceutical Supply Chain Agentic AI is an intelligent pharmaceutical supply chain management platform designed to improve product traceability, security, reliability, and operational visibility.

The platform combines Agentic AI, Retrieval-Augmented Generation (RAG), EPCIS event processing, and a centralized backend to support pharmaceutical supply chain operations.

It aims to help identify counterfeit products, monitor cold-chain conditions, validate pharmaceutical product information, investigate supply chain risks, and maintain reliable product traceability.

## 🎯 Key Objectives

- Improve pharmaceutical product traceability.
- Support counterfeit product identification.
- Monitor cold-chain conditions.
- Improve supply chain event reliability.
- Maintain secure and auditable operations.
- Automate operational workflows using AI agents.
- Provide intelligent evidence retrieval through RAG.

## 🏗️ System Architecture

The platform consists of three major layers:

### 1. Frontend Layer
**Streamlit**
- Interactive dashboard.
- Pharmaceutical supply chain monitoring.
- API communication.
- Operational visibility.

### 2. Backend Layer
**FastAPI**
- REST API endpoints.
- Authentication and authorization.
- Product and batch management.
- EPCIS event processing.
- Security monitoring.
- Database operations.

### 3. Intelligence Layer
**Agentic AI + RAG**
- Multi-agent orchestration.
- Product identity validation.
- Cold-chain monitoring.
- Counterfeit investigation.
- Regulatory evidence retrieval.
- Risk and traceability analysis.

## 🤖 AI Agent Modules

| Agent | Responsibility |
|---|---|
| Identity Agent | Product identity validation |
| Traceability Agent | Supply chain traceability |
| Cold Chain Agent | Temperature-related monitoring |
| Counterfeit Agent | Counterfeit risk identification |
| Regulatory Agent | Regulatory evidence processing |
| Investigation Agent | Supply chain investigation |

The agent registry and orchestration layer coordinate agent execution and processing workflows.

## 🔄 EPCIS Reliability Architecture

A key component of this project is reliable EPCIS event processing.

The reliability workflow includes:

1. EPCIS event ingestion.
2. Event validation and normalization.
3. Idempotency and duplicate protection.
4. Processing lease management.
5. Retry mechanism for failed events.
6. Dead Letter Queue (DLQ) handling.
7. Failed event recovery and replay.
8. Audit and integrity tracking.

**Reliability features:**
- Idempotent event processing.
- Controlled retry scheduling.
- Dead Letter Queue.
- Failed event recovery.
- Raw event preservation.
- Audit integrity monitoring.

## 🧠 Retrieval-Augmented Generation (RAG)

The RAG pipeline supports evidence-based information retrieval.

**Pipeline:**

Document Loading → Text Cleaning → Chunking → Embedding Generation → Vector Retrieval → Hybrid Retrieval → Reranking → Grounded Generation

Key modules include:
- Document Loader
- Chunking
- Embedding Service
- Dense Retriever
- BM25 Retriever
- Hybrid Retriever
- Cross Encoder
- Citation Builder
- Citation Validator

## 🔐 Security Features

- Authentication and authorization.
- Permission management.
- Token-based security.
- Rate limiting.
- Security headers.
- Audit logging.
- Security monitoring.

## 🛠️ Technology Stack

| Category | Technologies |
|---|---|
| Programming Language | Python |
| Backend | FastAPI |
| Frontend | Streamlit |
| AI Architecture | Agentic AI |
| LLM Integration | LLM-based generation |
| RAG | Retrieval-Augmented Generation |
| Retrieval | Dense Retrieval, BM25, Hybrid Retrieval |
| Data Processing | EPCIS |
| Database | SQL-based database integration |
| Vector Database | Qdrant integration |
| API Communication | REST API |
| MCP | Model Context Protocol |
| Testing | Pytest |
| Containerization | Docker |

## 📁 Project Structure

```text
Pharmaceutical-Supply-Chain-Agentic-AI/
│
├── backend/
│   ├── agents/
│   ├── api/
│   ├── core/
│   ├── data/
│   ├── database/
│   │   └── migrations/
│   ├── domain/
│   │   ├── schemas/
│   │   └── services/
│   ├── integrations/
│   │   └── epcis/
│   ├── mcp/
│   ├── orchestration/
│   ├── rag/
│   ├── repositories/
│   ├── schemas/
│   └── tests/
│
├── frontend/
│   ├── app.py
│   ├── api_client.py
│   └── .streamlit/
│
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .dockerignore
└── .gitignore
```

## ⚙️ Installation & Setup

### Prerequisites

- Python 3.11+
- Git
- VS Code
- Docker (optional)

### 1. Clone Repository

```bash
git clone https://github.com/YOUR_USERNAME/Pharmaceutical-Supply-Chain-Agentic-AI.git
```

```bash
cd Pharmaceutical-Supply-Chain-Agentic-AI
```

### 2. Create Virtual Environment

```bash
python -m venv .venv
```

Activate on Windows:

```powershell
.venv\Scripts\activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment

Create the required environment configuration using the provided example files.

For the frontend, configure:

```env
PHARMA_API_BASE_URL=http://127.0.0.1:8000
PHARMA_API_TIMEOUT=25
```

Configure other required backend environment variables according to your local setup. Never commit real credentials or API keys.

### 5. Start Backend

From the project root:

```bash
uvicorn backend.main:app --reload --port 8000
```

### 6. Start Frontend

Open another terminal:

```bash
streamlit run frontend/app.py
```

### 7. Access Application

- Frontend: http://localhost:8501
- Backend API: http://127.0.0.1:8000
- Swagger Documentation: http://127.0.0.1:8000/docs

*Use the configured backend entry point and database settings for your environment.*

## 🧪 Testing

Run backend tests using:

```bash
pytest backend/tests -v
```

## 🔌 MCP Server

The project includes a Model Context Protocol (MCP) server integration.

It provides a structured way for compatible AI clients to interact with pharmaceutical supply chain tools.

Start the MCP server:

```bash
python -m backend.mcp.server
```

Configure the required MCP authentication and connection settings before use.

## 🚀 Future Enhancements

- Advanced supply chain risk prediction.
- Real-time monitoring integrations.
- Improved multi-agent decision orchestration.
- Enhanced regulatory evidence intelligence.
- Production deployment and scalability improvements.

## 💡 Project Highlights

- Multi-Agent AI architecture.
- Pharmaceutical product traceability.
- EPCIS event reliability.
- Idempotency, Retry and DLQ mechanisms.
- RAG-based evidence retrieval.
- MCP server integration.
- Secure FastAPI backend.
- Interactive Streamlit frontend.

## 👨‍💻 Developer

**Sabarinathan A**

B.E. Electronics and Communication Engineering

**Areas of Interest:**
- Generative AI
- Agentic AI
- Retrieval-Augmented Generation
- Backend Development
- AI-powered Automation

GitHub: https://github.com/sabarinathan-raja

---

⭐ If you find this project interesting, consider giving this repository a star!

**Pharmaceutical Supply Chain Agentic AI — Building a Smarter, Safer and More Reliable Pharmaceutical Supply Chain.**