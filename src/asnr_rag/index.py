"""Azure AI Search index: schema (hybrid + semantic) and document upload."""
from __future__ import annotations

from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    AzureOpenAIVectorizer,
    AzureOpenAIVectorizerParameters,
    HnswAlgorithmConfiguration,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)

VECTOR_PROFILE = "hnsw-cosine"
VECTORIZER = "foundry-embedding"
SEMANTIC_CONFIG = "letters-semantic"
FRENCH = "fr.microsoft"
UPLOAD_BATCH = 100


def build_index(name: str, dimensions: int, openai_endpoint: str, embedding_model: str) -> SearchIndex:
    fields = [
        SimpleField(name="chunk_id", type=SearchFieldDataType.String, key=True),
        SimpleField(name="doc_id", type=SearchFieldDataType.String, filterable=True),
        SearchableField(name="letter_ref", filterable=True, facetable=True, analyzer_name="keyword"),
        SimpleField(name="inspection_date", type=SearchFieldDataType.String, filterable=True, sortable=True),
        SearchableField(name="site", filterable=True, facetable=True, analyzer_name=FRENCH),
        SearchableField(name="title", analyzer_name=FRENCH),
        SimpleField(name="section", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SearchableField(name="item_id", filterable=True, analyzer_name="keyword"),
        SimpleField(name="item_type", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SimpleField(name="page", type=SearchFieldDataType.Int32, filterable=True),
        SearchableField(name="content", analyzer_name=FRENCH),
        SearchField(
            name="embedding",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=dimensions,
            vector_search_profile_name=VECTOR_PROFILE,
        ),
    ]
    return SearchIndex(
        name=name,
        fields=fields,
        vector_search=VectorSearch(
            algorithms=[HnswAlgorithmConfiguration(name="hnsw", parameters={"metric": "cosine"})],
            profiles=[VectorSearchProfile(name=VECTOR_PROFILE, algorithm_configuration_name="hnsw", vectorizer_name=VECTORIZER)],
            # Query-time vectorization by the service (identity-based): lets Foundry portal agents run hybrid search.
            vectorizers=[
                AzureOpenAIVectorizer(
                    vectorizer_name=VECTORIZER,
                    parameters=AzureOpenAIVectorizerParameters(
                        resource_url=openai_endpoint.rstrip("/"), deployment_name=embedding_model, model_name=embedding_model
                    ),
                )
            ],
        ),
        semantic_search=SemanticSearch(
            default_configuration_name=SEMANTIC_CONFIG,
            configurations=[
                SemanticConfiguration(
                    name=SEMANTIC_CONFIG,
                    prioritized_fields=SemanticPrioritizedFields(
                        title_field=SemanticField(field_name="title"),
                        content_fields=[SemanticField(field_name="content")],
                        keywords_fields=[SemanticField(field_name="letter_ref"), SemanticField(field_name="item_id")],
                    ),
                )
            ],
        ),
    )


def recreate_index(endpoint: str, credential, name: str, dimensions: int, openai_endpoint: str, embedding_model: str) -> None:
    client = SearchIndexClient(endpoint, credential)
    if name in [i for i in client.list_index_names()]:
        client.delete_index(name)
    client.create_index(build_index(name, dimensions, openai_endpoint, embedding_model))


def update_schema(endpoint: str, credential, name: str, dimensions: int, openai_endpoint: str, embedding_model: str) -> None:
    """Apply the current schema to an existing index in place (documents and vectors are kept)."""
    SearchIndexClient(endpoint, credential).create_or_update_index(build_index(name, dimensions, openai_endpoint, embedding_model))


def upload(endpoint: str, credential, name: str, docs: list[dict]) -> int:
    client = SearchClient(endpoint, name, credential)
    ok = 0
    for i in range(0, len(docs), UPLOAD_BATCH):
        results = client.upload_documents(docs[i : i + UPLOAD_BATCH])
        failed = [r for r in results if not r.succeeded]
        if failed:
            raise RuntimeError(f"{len(failed)} documents rejected, first: {failed[0].key} {failed[0].error_message}")
        ok += len(results)
    return ok
