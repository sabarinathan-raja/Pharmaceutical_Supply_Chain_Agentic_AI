
"""
OpenSearch BM25 Retriever for Pharmaceutical Supply Chain Agentic AI.

Responsibilities:
- Index RAG evidence chunks in OpenSearch.
- Perform BM25 lexical retrieval.
- Support exact identifier lookup (GTIN, serial, batch, SOP).
- Apply evidence governance filters.
"""

import hashlib
from datetime import date
from typing import Any, Dict, Iterable, List, Optional

from opensearchpy import OpenSearch


class OpenSearchBM25Retriever:

    DEFAULT_INDEX = "pharmaceutical_evidence"

    IDENTIFIER_FIELDS = {
        "gtin": "gtin",
        "serial": "serial_number",
        "serial_number": "serial_number",
        "batch": "batch_number",
        "batch_number": "batch_number",
        "sop": "sop_id",
        "sop_id": "sop_id",
        "document_id": "document_id",
    }

    INDEX_MAPPING = {
        "settings": {
            "number_of_shards": 1,
            "number_of_replicas": 0,
            "analysis": {
                "analyzer": {
                    "evidence_analyzer": {
                        "type": "standard",
                        "lowercase": True,
                    }
                }
            },
        },
        "mappings": {
            "properties": {
                "document_id": {"type": "keyword"},
                "version": {"type": "keyword"},
                "file_hash": {"type": "keyword"},
                "chunk_id": {"type": "keyword"},
                "chunk_index": {"type": "integer"},
                "page_number": {"type": "integer"},
                "text": {
                    "type": "text",
                    "analyzer": "evidence_analyzer",
                },
                "section_heading": {
                    "type": "text",
                    "fields": {
                        "keyword": {"type": "keyword"}
                    },
                },
                "jurisdiction": {"type": "keyword"},
                "document_type": {"type": "keyword"},
                "approval_status": {"type": "keyword"},
                "effective_from": {"type": "date"},
                "effective_to": {
                    "type": "date",
                    "format": "yyyy-MM-dd||strict_date_optional_time",
                },
                "product_scope": {"type": "keyword"},
                "gtin": {"type": "keyword"},
                "serial_number": {"type": "keyword"},
                "batch_number": {"type": "keyword"},
                "sop_id": {"type": "keyword"},
                "source_file": {"type": "keyword"},
                "source_type": {"type": "keyword"},
                "content_types": {"type": "keyword"},
                "contains_table": {"type": "boolean"},
            }
        },
    }

    def __init__(
        self,
        hosts: Optional[List[Dict[str, Any]]] = None,
        index_name: str = DEFAULT_INDEX,
        username: Optional[str] = None,
        password: Optional[str] = None,
        use_ssl: bool = False,
        verify_certs: bool = False,
        create_index: bool = True,
        client: Optional[OpenSearch] = None,
    ):
        self.index_name = index_name

        if client is not None:
            self.client = client
        else:
            auth = None
            if username and password:
                auth = (username, password)

            self.client = OpenSearch(
                hosts=hosts or [
                    {"host": "localhost", "port": 9200}
                ],
                http_auth=auth,
                use_ssl=use_ssl,
                verify_certs=verify_certs,
                ssl_show_warn=False,
                timeout=30,
                max_retries=3,
                retry_on_timeout=True,
            )

        if create_index:
            self.ensure_index()

    def ensure_index(self) -> None:
        """Create the evidence index when it does not exist."""
        if not self.client.indices.exists(index=self.index_name):
            self.client.indices.create(
                index=self.index_name,
                body=self.INDEX_MAPPING,
            )

    @staticmethod
    def _stable_id(document: Dict[str, Any]) -> str:
        """Create a deterministic OpenSearch document ID."""
        identity = "|".join([
            str(document.get("document_id", "")),
            str(document.get("version", "")),
            str(document.get("file_hash", "")),
            str(document.get("page_number", "")),
            str(document.get("chunk_index", "")),
            str(document.get("chunk_id", "")),
            str(document.get("text", "")),
        ])

        return hashlib.sha256(
            identity.encode("utf-8")
        ).hexdigest()

    @staticmethod
    def _normalise_document(
        document: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Prepare a RAG chunk for indexing."""
        item = dict(document)

        identifiers = item.get("identifiers") or {}

        if isinstance(identifiers, dict):
            item.setdefault("gtin", identifiers.get("gtin"))
            item.setdefault(
                "serial_number",
                identifiers.get("serial_number"),
            )
            item.setdefault(
                "batch_number",
                identifiers.get("batch_number"),
            )
            item.setdefault("sop_id", identifiers.get("sop_id"))

        item["product_scope"] = item.get("product_scope") or []
        item["content_types"] = item.get("content_types") or []

        allowed_fields = {
            "document_id",
            "version",
            "file_hash",
            "chunk_id",
            "chunk_index",
            "page_number",
            "text",
            "section_heading",
            "jurisdiction",
            "document_type",
            "approval_status",
            "effective_from",
            "effective_to",
            "product_scope",
            "gtin",
            "serial_number",
            "batch_number",
            "sop_id",
            "source_file",
            "source_type",
            "content_types",
            "contains_table",
        }

        return {
            key: value
            for key, value in item.items()
            if key in allowed_fields and value is not None
        }

    def index_document(
        self,
        document: Dict[str, Any],
        refresh: bool = False,
    ) -> str:
        """Index one evidence chunk and return its stable ID."""
        if not isinstance(document, dict):
            raise TypeError("document must be a dictionary")

        text = document.get("text")

        if not isinstance(text, str) or not text.strip():
            raise ValueError("Document text cannot be empty")

        body = self._normalise_document(document)
        record_id = self._stable_id(document)

        self.client.index(
            index=self.index_name,
            id=record_id,
            body=body,
            refresh=refresh,
        )

        return record_id

    def index_documents(
        self,
        documents: Iterable[Dict[str, Any]],
        refresh: bool = True,
    ) -> int:
        """Index multiple chunks. Returns indexed document count."""
        count = 0

        for document in documents:
            self.index_document(document, refresh=False)
            count += 1

        if refresh and count:
            self.client.indices.refresh(index=self.index_name)

        return count

    def _build_governance_filters(
        self,
        jurisdiction: Optional[str] = None,
        product_gtin: Optional[str] = None,
        as_of_date: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        """
        Build evidence applicability filters.

        Only APPROVED evidence is eligible.
        Optional filters restrict jurisdiction, product and validity dates.
        """
        filters = [
            {"term": {"approval_status": "APPROVED"}}
        ]

        if jurisdiction:
            filters.append({
                "term": {"jurisdiction": jurisdiction}
            })

        if product_gtin:
            filters.append({
                "bool": {
                    "should": [
                        {"term": {"product_scope": product_gtin}},
                        {
                            "bool": {
                                "must_not": [
                                    {"exists": {"field": "product_scope"}}
                                ]
                            }
                        },
                        {"term": {"product_scope": ""}},
                    ],
                    "minimum_should_match": 1,
                }
            })

        if as_of_date:
            date_value = (
                as_of_date.isoformat()
                if isinstance(as_of_date, date)
                else str(as_of_date)
            )

            filters.append({
                "range": {
                    "effective_from": {"lte": date_value}
                }
            })

            filters.append({
                "bool": {
                    "should": [
                        {
                            "range": {
                                "effective_to": {"gte": date_value}
                            }
                        },
                        {
                            "bool": {
                                "must_not": [
                                    {"exists": {"field": "effective_to"}}
                                ]
                            }
                        },
                    ],
                    "minimum_should_match": 1,
                }
            })

        return filters

    def search(
        self,
        query: str,
        top_k: int = 5,
        jurisdiction: Optional[str] = None,
        product_gtin: Optional[str] = None,
        as_of_date: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        """Perform BM25 search with evidence applicability filters."""
        if not query or not query.strip():
            return []

        if top_k < 1:
            raise ValueError("top_k must be at least 1")

        body = {
            "size": top_k,
            "query": {
                "bool": {
                    "must": [{
                        "multi_match": {
                            "query": query,
                            "fields": [
                                "text^3",
                                "section_heading^2",
                                "document_id",
                            ],
                            "type": "best_fields",
                        }
                    }],
                    "filter": self._build_governance_filters(
                        jurisdiction=jurisdiction,
                        product_gtin=product_gtin,
                        as_of_date=as_of_date,
                    ),
                }
            },
        }

        response = self.client.search(
            index=self.index_name,
            body=body,
        )

        results = []

        for hit in response.get("hits", {}).get("hits", []):
            item = dict(hit.get("_source", {}))
            item["opensearch_score"] = hit.get("_score", 0.0)
            item["opensearch_id"] = hit.get("_id")
            results.append(item)

        return results

    def search_exact_identifier(
        self,
        identifier: str,
        identifier_type: Optional[str] = None,
        top_k: int = 10,
        jurisdiction: Optional[str] = None,
        product_gtin: Optional[str] = None,
        as_of_date: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search exact GTIN, serial, batch, SOP or document identifier.

        Governance filters are applied in addition to exact matching.
        """

        if not identifier or not identifier.strip():
            return []

        if top_k < 1:
            raise ValueError("top_k must be at least 1")

        if identifier_type:
            field = self.IDENTIFIER_FIELDS.get(
                identifier_type.lower()
            )

            if not field:
                raise ValueError(
                    f"Unsupported identifier type: {identifier_type}"
                )

            fields = [field]
        else:
            fields = list(self.IDENTIFIER_FIELDS.values())

        exact_queries = [
            {"term": {field: identifier.strip()}}
            for field in fields
        ]

        body = {
            "size": top_k,
            "query": {
                "bool": {
                    "should": exact_queries,
                    "minimum_should_match": 1,
                    "filter": self._build_governance_filters(
                        jurisdiction=jurisdiction,
                        product_gtin=product_gtin,
                        as_of_date=as_of_date,
                    ),
                }
            },
        }

        response = self.client.search(
            index=self.index_name,
            body=body,
        )

        results = []

        for hit in response.get("hits", {}).get("hits", []):
            item = dict(hit.get("_source", {}))
            item["opensearch_score"] = hit.get("_score", 0.0)
            item["opensearch_id"] = hit.get("_id")
            results.append(item)

        return results

    def delete_index(self) -> None:
        """Delete the configured index. Use only for controlled test cleanup."""
        if self.client.indices.exists(index=self.index_name):
            self.client.indices.delete(index=self.index_name)

    def ping(self) -> bool:
        return bool(self.client.ping())
